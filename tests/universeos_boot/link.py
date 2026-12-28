"""Compile the exact Nebula entry and the separate Limine adapter, then audit the ELF."""

from __future__ import annotations

import platform
from pathlib import Path

from .elf import IDENT, inspect_kernel
from .verified import (
    BOOT,
    MIB,
    PROFILE,
    archive,
    execute,
    require,
    sha,
    snapshot,
    stage_executable,
    unpack,
)

TARGET = "x86_64-unknown-none"
SOURCES = (
    "early_faults.h",
    "early_stack.h",
    "kernel.nb",
    "limine_adapter.c",
    "include/stdint.h",
    "linker.ld",
)
NEBULA_ARGS = (
    "build",
    "kernel.nb",
    "--emit",
    "freestanding-object",
    "--target",
    TARGET,
    "--panic",
    "trap",
    "--mode",
    "release",
    "--warnings-as-errors",
    "--out-dir",
    "payload",
)
# Mirror kUosX86_64RequiredCompilerAbiArguments for the C-only adapter.
ABI_ARGS = (
    "-m64",
    "-mabi=sysv",
    "-mno-red-zone",
    "-mno-80387",
    "-mno-mmx",
    "-mno-sse",
    "-mno-sse2",
)
ADAPTER_ARGS = (
    "--target=" + TARGET,
    "--no-default-config",
    "-x",
    "c",
    "-std=c11",
    "-ffreestanding",
    "-nostdinc",
    "-I",
    "include",
    *ABI_ARGS,
    "-mcmodel=kernel",
    "-fno-builtin",
    "-fno-stack-protector",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-fno-pic",
    "-fno-pie",
    "-fno-ident",
    "-fno-addrsig",
    "-Wall",
    "-Wextra",
    "-Wpedantic",
    "-Werror",
    "-O2",
    "-c",
    "-o",
    "limine_adapter.o",
    "--",
    "limine_adapter.c",
)
LINK_ARGS = (
    "-flavor",
    "gnu",
    "-m",
    "elf_x86_64",
    "-static",
    "-nostdlib",
    "--no-undefined",
    "--fatal-warnings",
    "--orphan-handling=error",
    "--build-id=none",
    "-z",
    "max-page-size=4096",
    "-z",
    "noexecstack",
    "-T",
    "linker.ld",
    "-o",
    "kernel.elf",
    "limine_adapter.o",
    "kernel.o",
)
LINK_MEMBERS = {"kernel.o", "kernel.o.nebmeta", "limine_adapter.o", "kernel.elf"}


def check_object(obj: bytes, metadata: bytes) -> None:
    require(
        obj.startswith(IDENT + b"\x01\x00\x3e\x00") and len(obj) <= MIB,
        "bad payload ELF",
    )
    require(len(metadata) <= 4096, "oversized payload metadata")
    fields = {
        "version": "6",
        "mode": "release",
        "profile": "deep",
        "artifact_kind": "freestanding-object",
        "compiler_schema_version": "1",
        "cache_schema_version": "5",
        "strict_region": "1",
        "warnings_as_errors": "1",
        "no_std": "1",
        "runtime_profile": "system",
        "target": TARGET,
        "panic_policy": "trap",
        "artifact_size": str(len(obj)),
        "artifact_sha256": sha(obj),
    }
    lines = metadata.decode("ascii").splitlines()
    require(len(lines) == len(fields) + 1, "unexpected field count")
    actual = dict(line.split("=", 1) for line in lines)
    key = actual.pop("build_inputs_sha256", "")
    require(
        actual == fields
        and len(key) == 64
        and all(c in "0123456789abcdef" for c in key),
        "inconsistent object metadata",
    )


def sources() -> dict[str, bytes]:
    files = {name: snapshot(BOOT / "smoke" / name, 65536) for name in SOURCES}
    files["include/limine.h"] = snapshot(
        BOOT / "protocol/limine.h", 65536, PROFILE["protocol"]
    )
    return files


def identity(inputs: dict[str, bytes], compiler: str) -> dict:
    return {
        "sources": {k: sha(v) for k, v in inputs.items()},
        "compiler": compiler,
        "flags": [list(NEBULA_ARGS), list(ADAPTER_ARGS), list(LINK_ARGS)],
    }


def check_link(data: bytes) -> bytes:
    files, proof = unpack(data, "link", LINK_MEMBERS)
    compiler = proof.get("compiler")
    require(
        type(compiler) is str
        and len(compiler) == 64
        and all(c in "0123456789abcdef" for c in compiler),
        "missing compiler identity",
    )
    require(
        proof == identity(sources(), compiler),
        "different compiler options or boot sources",
    )
    check_object(files["kernel.o"], files["kernel.o.nebmeta"])
    require(
        files["limine_adapter.o"].startswith(IDENT + b"\x01\x00\x3e\x00"),
        "adapter is not ET_REL",
    )
    inspect_kernel(files["kernel.elf"])
    return files["kernel.elf"]


def build(work: Path, compiler: Path, digest: str, clang: Path, lld: Path) -> bytes:
    require(
        platform.system() == "Darwin" and platform.machine() == "arm64",
        "the pinned link tools require macOS arm64",
    )
    inputs = sources()
    (work / "include").mkdir()
    for name, data in inputs.items():
        (work / name).write_bytes(data)
    bindir = work / "toolchain/bin"
    bindir.mkdir(parents=True)
    stage_executable(compiler, work / "nebula", digest)
    stage_executable(clang, bindir / "clang++", PROFILE["link"]["clang++"])
    stage_executable(lld, work / "rust-lld", PROFILE["link"]["rust-lld"])
    execute(
        work,
        [
            str(work / "nebula"),
            *NEBULA_ARGS,
            "--freestanding-toolchain-root",
            str(bindir.parent),
        ],
        60,
    )
    obj = snapshot(work / "payload/kernel.o", MIB)
    metadata = snapshot(work / "payload/kernel.o.nebmeta", 4096)
    check_object(obj, metadata)
    (work / "kernel.o").write_bytes(obj)
    execute(work, [str(bindir / "clang++"), *ADAPTER_ARGS], 30)
    adapter = snapshot(work / "limine_adapter.o", MIB)
    execute(work, [str(work / "rust-lld"), *LINK_ARGS], 30)
    kernel = snapshot(work / "kernel.elf", 2 * MIB)
    require(
        snapshot(work / "kernel.o", MIB) == obj
        and snapshot(work / "limine_adapter.o", MIB) == adapter,
        "link input changed",
    )
    files = {
        "kernel.o": obj,
        "kernel.o.nebmeta": metadata,
        "limine_adapter.o": adapter,
        "kernel.elf": kernel,
    }
    result = archive("link", files, identity(inputs, digest))
    check_link(result)
    return result
