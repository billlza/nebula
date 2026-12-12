#!/usr/bin/env python3
"""Enforce Nebula's repository-wide logical source-line budget."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

from module_size_lexing import LexingError, logical_line_count, source_kind

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_POLICY = Path("scripts/module_size_policy.json")
SCHEMA_VERSION = 1
MAXIMUM_LOGICAL_LINES = 400

# Keep this list closed: changing coverage requires changing and reviewing this script.
SOURCE_ROOTS = (
    ".github/workflows",
    "benchmarks",
    "boot",
    "cli",
    "cmake",
    "codegen",
    "examples",
    "experimental",
    "frontend",
    "nir",
    "official",
    "packaging",
    "passes",
    "runtime",
    "scripts",
    "std",
    "tests",
    "tooling",
    "tools",
)
ROOT_SOURCE_FILES = ("CMakeLists.txt",)
EXCLUSION_REASONS = {
    "boot/uos-x86_64-limine-v1/protocol/limine.h": (
        "third-party Limine protocol header; maintained and updated from upstream"
    ),
    "official/nebula-crypto/native/vendor": (
        "third-party cryptography sources; maintained and updated from upstream"
    ),
    "official/nebula-tls/native/include/nebula_tls_default_roots.hpp": (
        "generated CA bundle header; source data is validated by its dedicated sync gate"
    ),
    "official/nebula-tls/native/vendor": (
        "third-party TLS sources; maintained and updated from upstream"
    ),
}
TOP_LEVEL_KEYS = {"schema_version", "maximum_logical_lines", "excluded_paths", "legacy_files"}


class PolicyError(ValueError):
    """The policy or source contract is malformed."""


def _is_safe_relative_path(value: Any) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return not path.is_absolute() and all(part not in {"", ".", ".."} for part in path.parts)


def _canonical_exclusions(exclusions: Mapping[str, str]) -> list[dict[str, str]]:
    return [{"path": path, "reason": exclusions[path]} for path in sorted(exclusions)]


def parse_policy(payload: Any, exclusions: Mapping[str, str]) -> dict[str, int]:
    if not isinstance(payload, dict):
        raise PolicyError("module-size policy must be a JSON object")
    unknown = sorted(set(payload) - TOP_LEVEL_KEYS)
    missing = sorted(TOP_LEVEL_KEYS - set(payload))
    if unknown:
        raise PolicyError(f"module-size policy has unknown keys: {unknown}")
    if missing:
        raise PolicyError(f"module-size policy is missing keys: {missing}")
    if type(payload["schema_version"]) is not int or payload["schema_version"] != SCHEMA_VERSION:
        raise PolicyError(f"schema_version must be integer {SCHEMA_VERSION}")
    maximum = payload["maximum_logical_lines"]
    if type(maximum) is not int or maximum != MAXIMUM_LOGICAL_LINES:
        raise PolicyError(f"maximum_logical_lines must be integer {MAXIMUM_LOGICAL_LINES}")
    if payload["excluded_paths"] != _canonical_exclusions(exclusions):
        raise PolicyError(
            "excluded_paths must exactly match the reviewed exclusions in the checker"
        )

    entries = payload["legacy_files"]
    if not isinstance(entries, list):
        raise PolicyError("legacy_files must be an array")
    legacy: dict[str, int] = {}
    ordered_paths: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != {"path", "maximum_logical_lines"}:
            raise PolicyError(
                f"legacy_files[{index}] must contain only path and maximum_logical_lines"
            )
        path = entry["path"]
        maximum = entry["maximum_logical_lines"]
        if not _is_safe_relative_path(path):
            raise PolicyError(f"legacy_files[{index}].path must be a safe repository-relative path")
        if path in legacy:
            raise PolicyError(f"duplicate legacy file: {path}")
        if type(maximum) is not int or maximum <= MAXIMUM_LOGICAL_LINES:
            raise PolicyError(
                f"{path}: legacy maximum_logical_lines must be an integer above "
                f"{MAXIMUM_LOGICAL_LINES}"
            )
        legacy[path] = maximum
        ordered_paths.append(path)
    if ordered_paths != sorted(ordered_paths):
        raise PolicyError("legacy_files must be sorted by path")
    return legacy


def _is_excluded(relative_path: str, exclusions: Mapping[str, str]) -> bool:
    return any(
        relative_path == excluded or relative_path.startswith(excluded + "/")
        for excluded in exclusions
    )


def _git_visible_paths(repo_root: Path) -> set[str] | None:
    if not (repo_root / ".git").exists():
        return None
    result = subprocess.run(
        [
            "git", "-C", str(repo_root), "ls-files", "--cached", "--others",
            "--exclude-standard", "-z",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise PolicyError(f"cannot enumerate repository source files: {detail}")
    return {
        path.decode("utf-8", errors="surrogateescape")
        for path in result.stdout.split(b"\0")
        if path
    }


def scan_repository(
    repo_root: Path,
    source_roots: Sequence[str] = SOURCE_ROOTS,
    root_source_files: Sequence[str] = ROOT_SOURCE_FILES,
    exclusions: Mapping[str, str] = EXCLUSION_REASONS,
) -> dict[str, int]:
    candidates: dict[str, Path] = {}
    visible_paths = _git_visible_paths(repo_root)
    if visible_paths is not None:
        outside_scope = sorted(
            path
            for path in visible_paths
            if source_kind(path) is not None
            and not _is_excluded(path, exclusions)
            and path not in root_source_files
            and not any(path.startswith(root + "/") for root in source_roots)
        )
        if outside_scope:
            raise PolicyError(f"source file is outside the closed source roots: {outside_scope[0]}")
    for source_root in source_roots:
        directory = repo_root / source_root
        if not directory.is_dir():
            raise PolicyError(f"configured source root does not exist: {source_root}")
        for path in directory.rglob("*"):
            relative = path.relative_to(repo_root).as_posix()
            if source_kind(relative) is None or _is_excluded(relative, exclusions):
                continue
            if visible_paths is not None and relative not in visible_paths:
                continue
            if path.is_symlink():
                raise PolicyError(f"source symlink is not allowed: {relative}")
            if path.is_file():
                candidates[relative] = path
    for relative in root_source_files:
        path = repo_root / relative
        if not path.is_file():
            raise PolicyError(f"configured source file does not exist: {relative}")
        candidates[relative] = path
    for excluded in exclusions:
        if not (repo_root / excluded).exists():
            raise PolicyError(f"configured excluded path does not exist: {excluded}")
    return {
        relative: logical_line_count(candidates[relative], relative)
        for relative in sorted(candidates)
    }


def check_repository(
    repo_root: Path,
    payload: Any,
    source_roots: Sequence[str] = SOURCE_ROOTS,
    root_source_files: Sequence[str] = ROOT_SOURCE_FILES,
    exclusions: Mapping[str, str] = EXCLUSION_REASONS,
) -> list[str]:
    legacy = parse_policy(payload, exclusions)
    counts = scan_repository(repo_root, source_roots, root_source_files, exclusions)
    errors: list[str] = []
    for path, maximum in legacy.items():
        if path not in counts:
            errors.append(
                f"legacy policy entry is missing, excluded, or outside source scope: {path}"
            )
            continue
        current = counts[path]
        if current <= MAXIMUM_LOGICAL_LINES:
            errors.append(
                f"{path}: now has {current} logical lines; remove its legacy policy entry"
            )
        elif current > maximum:
            errors.append(f"{path}: grew from legacy maximum {maximum} to {current} logical lines")
        elif current < maximum:
            errors.append(
                f"{path}: decreased from {maximum} to {current} logical lines; "
                "lower its legacy maximum"
            )

    for path, current in counts.items():
        if current > MAXIMUM_LOGICAL_LINES and path not in legacy:
            errors.append(
                f"{path}: {current} logical lines exceeds {MAXIMUM_LOGICAL_LINES}; "
                "split responsibilities or add a reviewed legacy baseline"
            )
    return errors


def canonical_policy(repo_root: Path) -> dict[str, Any]:
    counts = scan_repository(repo_root)
    return {
        "schema_version": SCHEMA_VERSION,
        "maximum_logical_lines": MAXIMUM_LOGICAL_LINES,
        "excluded_paths": _canonical_exclusions(EXCLUSION_REASONS),
        "legacy_files": [
            {"path": path, "maximum_logical_lines": count}
            for path, count in counts.items()
            if count > MAXIMUM_LOGICAL_LINES
        ],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--print-current-policy", action="store_true",
                        help="print a canonical policy for deliberate review and refresh")
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    try:
        if args.print_current_policy:
            print(json.dumps(canonical_policy(repo_root), indent=2) + "\n", end="")
            return 0
        policy_path = args.policy if args.policy.is_absolute() else repo_root / args.policy
        payload = json.loads(policy_path.read_text(encoding="utf-8"))
        errors = check_repository(repo_root, payload)
    except (OSError, json.JSONDecodeError, LexingError, PolicyError) as exc:
        print(f"module-size policy error: {exc}", file=sys.stderr)
        return 2
    if errors:
        for error in errors:
            print(f"module-size policy violation: {error}", file=sys.stderr)
        return 1
    print("module-size policy passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
