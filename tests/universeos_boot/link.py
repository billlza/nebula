"""Compile the exact Nebula entry and the separate Limine adapter, then audit the ELF."""

from __future__ import annotations

import platform
from pathlib import Path

from .elf import IDENT, PAGE, inspect_kernel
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
    "apic.h",
    "context.h",
    "dispatch.h",
    "early_faults.h",
    "frame.h",
    "frames.h",
    "paging.h",
    "runqueue.h",
    "scheduler.h",
    "workload.h",
    "task.ld",
    "task_image.S",
    "task.nb",
    "early_stack.h",
    "kernel.nb",
    "limine_adapter.c",
    "include/stdint.h",
    "linker.ld",
)


def compile_args(stem: str) -> tuple[str, ...]:
    return (
        "build",
        stem + ".nb",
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
        stem,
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
LINK_BASE = (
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
)

TASK_LINK = (
    *LINK_BASE,
    "--oformat=binary",
    "-T",
    "task.ld",
    "-o",
    "task.bin",
    "task.o",
)
TASK_EMBED = (
    "--target=" + TARGET,
    "--no-default-config",
    "-x",
    "assembler",
    "-c",
    "-o",
    "task_image.o",
    "--",
    "task_image.S",
)
LINK_ARGS = (
    *LINK_BASE,
    "-T",
    "linker.ld",
    "-o",
    "kernel.elf",
    "limine_adapter.o",
    "kernel.o",
    "task_image.o",
)
LINK_MEMBERS = {
    "kernel.o",
    "kernel.o.nebmeta",
    "limine_adapter.o",
    "kernel.elf",
    "task.o",
    "task.o.nebmeta",
    "task.bin",
    "task_image.o",
}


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
        "flags": [
            list(cmd)
            for cmd in (
                compile_args("kernel"),
                compile_args("task"),
                ADAPTER_ARGS,
                TASK_LINK,
                TASK_EMBED,
                LINK_ARGS,
            )
        ],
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
    for name in ("kernel", "task"):
        check_object(files[name + ".o"], files[name + ".o.nebmeta"])
    for name in ("limine_adapter.o", "task_image.o"):
        require(
            files[name].startswith(IDENT + b"\x01\x00\x3e\x00")
            and len(files[name]) <= MIB,
            "adapter is not ET_REL",
        )
    inspect_kernel(files["kernel.elf"], files["task.bin"])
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
    tool = str(bindir / "clang++")
    linker = str(work / "rust-lld")
    files = {}
    for name in ("kernel", "task"):
        execute(
            work,
            [
                str(work / "nebula"),
                *compile_args(name),
                "--freestanding-toolchain-root",
                str(bindir.parent),
            ],
            60,
        )
        objname = name + ".o"
        obj = snapshot(work / name / objname, MIB)
        metadata = snapshot(work / name / (objname + ".nebmeta"), 4096)
        check_object(obj, metadata)
        (work / objname).write_bytes(obj)
        files[objname] = obj
        files[objname + ".nebmeta"] = metadata
    execute(work, [tool, *ADAPTER_ARGS], 30)
    files["limine_adapter.o"] = snapshot(work / "limine_adapter.o", MIB)
    execute(work, [linker, *TASK_LINK], 30)
    files["task.bin"] = snapshot(work / "task.bin", PAGE)
    execute(work, [tool, *TASK_EMBED], 30)
    files["task_image.o"] = snapshot(work / "task_image.o", MIB)
    execute(work, [linker, *LINK_ARGS], 30)
    for name, content in files.items():
        if not name.endswith(".nebmeta"):
            require(snapshot(work / name, MIB) == content, "link input changed")
    for name, content in inputs.items():
        require(snapshot(work / name, 65536) == content, "boot source changed")
    files["kernel.elf"] = snapshot(work / "kernel.elf", 2 * MIB)
    result = archive("link", files, identity(inputs, digest))
    check_link(result)
    return result
