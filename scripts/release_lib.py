from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class ReleaseTarget:
    platform: str
    arch: str
    archive_kind: str

    @property
    def target(self) -> str:
        return f"{self.platform}-{self.arch}"

    @property
    def binary_name(self) -> str:
        return "nebula.exe" if self.platform == "windows" else "nebula"

    @property
    def archive_name_suffix(self) -> str:
        return self.target

    @property
    def archive_extension(self) -> str:
        return ".zip" if self.archive_kind == "zip" else ".tar.gz"


RUNTIME_HEADER_PATHS = (
    "include/runtime/bytes.hpp",
    "include/runtime/file_io.hpp",
    "include/runtime/http_route.hpp",
    "include/runtime/json_encoding.hpp",
    "include/runtime/native_socket.hpp",
    "include/runtime/nebula_runtime.hpp",
    "include/runtime/pinned.hpp",
    "include/runtime/posix_exit.hpp",
    "include/runtime/posix_process.hpp",
    "include/runtime/reactor.hpp",
    "include/runtime/region_allocator.hpp",
    "include/runtime/result.hpp",
    "include/runtime/scoped_threads.hpp",
    "include/runtime/shared_capture.hpp",
    "include/runtime/text.hpp",
    "include/runtime/vec.hpp",
)


SUPPORTED_TARGETS = {
    "darwin-x86_64": ReleaseTarget(platform="darwin", arch="x86_64", archive_kind="tar.gz"),
    "darwin-arm64": ReleaseTarget(platform="darwin", arch="arm64", archive_kind="tar.gz"),
    "linux-x86_64": ReleaseTarget(platform="linux", arch="x86_64", archive_kind="tar.gz"),
    "windows-x86_64": ReleaseTarget(platform="windows", arch="x86_64", archive_kind="zip"),
}
RELEASE_DOC_TREE_ROOTS = ("docs/universeos", "spec", "rfcs")
RELEASE_DOC_FILE_SUFFIXES = {".md", ".ebnf"}


def repo_root_from(path: Path) -> Path:
    return path.resolve().parents[1]


def read_repo_version(repo_root: Path) -> str:
    return (repo_root / "VERSION").read_text(encoding="utf-8").strip()


def read_release_repository(repo_root: Path) -> str:
    repo_file = repo_root / "RELEASE_REPOSITORY"
    if repo_file.exists():
        return repo_file.read_text(encoding="utf-8").strip()
    return "billlza/nebula"


def release_notes_name(version: str) -> str:
    return f"RELEASE_NOTES_v{version}.md"


def release_notes_path(repo_root: Path, version: str) -> Path:
    return repo_root / release_notes_name(version)


def release_doc_tree_sources(repo_root: Path) -> list[Path]:
    sources: list[Path] = []
    for rel_root in RELEASE_DOC_TREE_ROOTS:
        root = repo_root / rel_root
        if not root.is_dir():
            raise FileNotFoundError(f"release documentation root missing: {rel_root}")
        sources.extend(
            path
            for path in root.rglob("*")
            if path.is_file() and path.suffix in RELEASE_DOC_FILE_SUFFIXES
        )
    return sorted(sources)


def release_doc_install_relpaths(repo_root: Path) -> list[str]:
    return [
        (Path("share/doc/nebula") / path.relative_to(repo_root)).as_posix()
        for path in release_doc_tree_sources(repo_root)
    ]


def github_release_base_url(repository: str, version: str) -> str:
    return f"https://github.com/{repository}/releases/download/v{version}"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def staging_dir_name(version: str, target: ReleaseTarget) -> str:
    return f"nebula-v{version}-{target.archive_name_suffix}"


def archive_name(version: str, target: ReleaseTarget) -> str:
    return staging_dir_name(version, target) + target.archive_extension


def backend_sdk_stage_name(version: str) -> str:
    return f"nebula-backend-sdk-v{version}-linux-x86_64"


def backend_sdk_archive_name(version: str) -> str:
    return backend_sdk_stage_name(version) + ".tar.gz"


def ensure_supported_target(target_name: str) -> ReleaseTarget:
    if target_name not in SUPPORTED_TARGETS:
        raise SystemExit(f"unsupported release target: {target_name}")
    return SUPPORTED_TARGETS[target_name]


def write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def find_cmake_build_dir(binary: Path) -> Path:
    for candidate in [binary.parent, *binary.parents]:
        if (candidate / "CMakeCache.txt").exists():
            return candidate
    raise SystemExit(f"could not locate CMake build directory for binary: {binary}")


def _iter_windows_runtime_deps(binary: Path) -> list[Path]:
    # Use the same Windows compiler tooling as the build, with one dependency
    # graph for CI and release packaging. Parsing localized ldd output is lossy.
    script = Path(__file__).resolve().parents[1] / "cmake" / "WindowsRuntimeDependencies.cmake"
    with tempfile.TemporaryDirectory(prefix="nebula-runtime-") as temporary:
        listing = Path(temporary) / "dependencies.txt"
        subprocess.run(
            [
                "cmake",
                f"-DNEBULA_BINARY={binary.resolve(strict=True).as_posix()}",
                f"-DNEBULA_OUTPUT={listing.as_posix()}",
                "-P",
                str(script),
            ],
            check=True,
            timeout=90,
        )
        dependencies = []
        for name in listing.read_text(encoding="utf-8").splitlines():
            if not name:
                continue
            dependency = Path(name)
            if not dependency.is_absolute() or dependency.suffix.lower() != ".dll" or not dependency.is_file():
                raise SystemExit(f"invalid Windows runtime dependency for {binary.name}: {name!r}")
            dependencies.append(dependency)
        return dependencies


def bundle_windows_runtime_deps(binary: Path, dest_dir: Path) -> list[Path]:
    if os.name != "nt":
        return []
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve()
    copied: list[Path] = []
    seen: set[Path] = set()
    for dep in _iter_windows_runtime_deps(binary):
        resolved = dep.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.is_relative_to(system_root):
            continue
        target = dest_dir / resolved.name
        if resolved == target.absolute():
            continue
        shutil.copy2(resolved, target)
        copied.append(target)
    return copied
