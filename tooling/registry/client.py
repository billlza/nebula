"""Client for the hosted registry, invoked with the selected Python interpreter."""

from __future__ import annotations

import argparse
import math
import os
import subprocess
import tempfile
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib import error, request

from registry_archive import (
    TreeSnapshot,
    extract_package_archive,
    write_package_archive,
)
from registry_contract import (
    PackageIdentity,
    RegistryContractError,
    RegistryEndpoint,
    manifest_identity,
    read_contract_file,
    registry_headers,
    registry_opener,
    validate_dependency_alias,
    validate_package_contract_files,
    validate_package_root,
    validate_token,
)
from registry_resources import (
    MAX_ARCHIVE_BYTES,
    MAX_CLOSURE_PACKAGES,
    MAX_DEPENDENCIES_PER_MANIFEST,
    MAX_JSON_BYTES,
    RegistryArchiveError,
    RegistryLimitError,
    RegistryResourceError,
    copy_http_response,
    iter_file_chunks,
    optional_content_length,
    read_bounded,
    read_json_response,
)
from registry_transaction import (
    RegistryBusyError,
    RegistryCleanupError,
    RegistryConflictError,
    RegistryContainmentError,
    RegistryRollbackError,
    RegistryRoot,
    RegistryTransactionError,
)

MAX_TIMEOUT_SECONDS = 300.0


def read_toml(path: Path) -> dict[str, Any]:
    return read_contract_file(path, max_bytes=MAX_JSON_BYTES)


def default_timeout_seconds() -> float:
    raw = os.environ.get("NEBULA_REGISTRY_TIMEOUT_SECONDS", "15")
    try:
        timeout = float(raw)
    except ValueError as exc:
        raise RegistryContractError(f"invalid NEBULA_REGISTRY_TIMEOUT_SECONDS: {raw}") from exc
    if not math.isfinite(timeout) or timeout <= 0 or timeout > MAX_TIMEOUT_SECONDS:
        raise RegistryContractError(
            f"NEBULA_REGISTRY_TIMEOUT_SECONDS must be finite and in (0, {MAX_TIMEOUT_SECONDS:g}]"
        )
    return timeout


def http_json(url: str, token: str | None, timeout_seconds: float) -> dict[str, Any]:
    req = request.Request(url, headers=registry_headers(token), method="GET")
    with registry_opener().open(req, timeout=timeout_seconds) as response:
        return read_json_response(response)


def http_download(
    url: str,
    token: str | None,
    timeout_seconds: float,
    destination: Path,
) -> int:
    req = request.Request(url, headers=registry_headers(token), method="GET")
    with (
        registry_opener().open(req, timeout=timeout_seconds) as response,
        destination.open("xb") as output,
    ):
        return copy_http_response(response, output, maximum=MAX_ARCHIVE_BYTES)


def http_put_archive(
    url: str,
    token: str | None,
    archive_path: Path,
    timeout_seconds: float,
) -> dict[str, Any]:
    size = archive_path.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        raise RegistryLimitError(f"archive exceeds the {MAX_ARCHIVE_BYTES}-byte limit")
    headers = registry_headers(token)
    headers["Content-Type"] = "application/gzip"
    headers["Content-Length"] = str(size)
    req = request.Request(
        url,
        headers=headers,
        data=iter_file_chunks(archive_path),
        method="PUT",
    )
    with registry_opener().open(req, timeout=timeout_seconds) as response:
        return read_json_response(response)


def manifest_path_for(project: Path) -> Path:
    if project.is_dir():
        return project / "nebula.toml"
    return project


def package_identity(project: Path) -> PackageIdentity:
    manifest = read_toml(manifest_path_for(project))
    try:
        return manifest_identity(manifest)
    except RegistryContractError as exc:
        raise RegistryContractError(f"publish target has no valid [package] identity: {project}") from exc


def registry_root_for(project: Path, override: str | None) -> Path:
    if override:
        return Path(override).expanduser().absolute()
    env = os.environ.get("NEBULA_REGISTRY_ROOT")
    if env:
        return Path(env).expanduser().absolute()
    return (project / ".nebula" / "registry").absolute()


def validate_package_payload(
    package_root: Path, expected: PackageIdentity
) -> tuple[list[PackageIdentity], TreeSnapshot]:
    return validate_package_root(package_root, expected)


@dataclass(frozen=True)
class MirrorResult:
    target: Path
    dependencies: tuple[PackageIdentity, ...]


def mirror_package(
    endpoint: RegistryEndpoint,
    token: str | None,
    identity: PackageIdentity,
    registry: RegistryRoot,
    timeout_seconds: float,
    force: bool = False,
) -> MirrorResult:
    with registry.transaction(identity, force=force) as transaction:
        if transaction.archive_path is None or transaction.payload_root is None:
            raise RegistryTransactionError("registry mirror transaction did not initialize")
        http_download(
            endpoint.archive(identity),
            token,
            timeout_seconds,
            transaction.archive_path,
        )
        with transaction.archive_path.open("rb") as archive_file:
            tree = extract_package_archive(archive_file, transaction.payload_root)
        dependencies = validate_package_contract_files(transaction.payload_root, identity)
        commit = transaction.commit(tree)
        return MirrorResult(commit.target, tuple(dependencies))


def collect_version_dependencies(manifest_path: Path) -> list[PackageIdentity]:
    manifest = read_toml(manifest_path)
    dependencies = manifest.get("dependencies", {})
    if not isinstance(dependencies, Mapping):
        raise RegistryContractError("manifest [dependencies] must be a table")
    if len(dependencies) > MAX_DEPENDENCIES_PER_MANIFEST:
        raise RegistryLimitError("manifest exceeds the dependency limit")
    out: list[PackageIdentity] = []
    for alias, value in dependencies.items():
        if isinstance(value, str):
            validated_alias = validate_dependency_alias(alias, exact_version=True)
            out.append(PackageIdentity(validated_alias, value))
    return out


def mirror_dependency_closure(
    endpoint: RegistryEndpoint,
    token: str | None,
    manifest_path: Path,
    registry: RegistryRoot,
    timeout_seconds: float,
) -> None:
    initial = list(dict.fromkeys(collect_version_dependencies(manifest_path)))
    if len(initial) > MAX_CLOSURE_PACKAGES:
        raise RegistryLimitError("dependency closure exceeds the 1024-package limit")
    queue = deque(initial)
    queued = set(initial)
    seen: set[PackageIdentity] = set()
    while queue:
        identity = queue.popleft()
        queued.discard(identity)
        if identity in seen:
            continue
        seen.add(identity)
        mirrored = mirror_package(endpoint, token, identity, registry, timeout_seconds)
        for dependency in mirrored.dependencies:
            if dependency in seen or dependency in queued:
                continue
            if len(seen) + len(queued) >= MAX_CLOSURE_PACKAGES:
                raise RegistryLimitError("dependency closure exceeds the 1024-package limit")
            queue.append(dependency)
            queued.add(dependency)


def run_nebula(
    binary: str,
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [binary, *args], cwd=cwd, env=env, text=True, capture_output=True, check=False
    )


def nebula_child_environment(**overrides: str) -> dict[str, str]:
    """Build the least-privilege environment for the local Nebula child."""
    env = dict(os.environ)
    env.pop("NEBULA_REGISTRY_TOKEN", None)
    env.update(overrides)
    return env


def _print_packages(payload: dict[str, Any]) -> None:
    packages = payload.get("packages")
    if not isinstance(packages, list):
        raise RegistryResourceError("registry package response is missing a packages array")
    for package in packages:
        if not isinstance(package, Mapping):
            raise RegistryResourceError("registry package entry must be an object")
        name = package.get("name")
        versions = package.get("versions")
        if not isinstance(name, str) or not isinstance(versions, list) or not all(
            isinstance(version, str) for version in versions
        ):
            raise RegistryResourceError("registry package entry has an invalid shape")
        validated_name = PackageIdentity(name, "0").name
        validated = [PackageIdentity(validated_name, version).version for version in versions]
        print(f"{validated_name} {','.join(validated)}".rstrip())


def command_list(args: argparse.Namespace) -> int:
    payload = http_json(args.endpoint.packages(query=args.query), args.token, args.timeout_seconds)
    _print_packages(payload)
    return 0


def command_search(args: argparse.Namespace) -> int:
    payload = http_json(args.endpoint.packages(query=args.query), args.token, args.timeout_seconds)
    _print_packages(payload)
    return 0


def command_mirror(args: argparse.Namespace) -> int:
    identity = PackageIdentity(args.name, args.version)
    registry = RegistryRoot(Path(args.out_root))
    mirrored = mirror_package(
        args.endpoint,
        args.token,
        identity,
        registry,
        args.timeout_seconds,
        args.force,
    )
    print(f"mirrored: {identity.source_hint} -> {mirrored.target}")
    return 0


def command_push(args: argparse.Namespace) -> int:
    project = Path(args.project).absolute()
    identity = package_identity(project)
    binary = args.nebula_binary
    with tempfile.TemporaryDirectory(prefix="nebula-registry-push-") as tmp_dir:
        temp_root = Path(tmp_dir) / "registry"
        temp_root.mkdir(parents=True, mode=0o700)
        env = nebula_child_environment(NEBULA_REGISTRY_ROOT=str(temp_root))
        result = run_nebula(
            binary,
            ["publish", str(project), *(["--force"] if args.force else [])],
            cwd=project.parent,
            env=env,
        )
        if result.returncode != 0:
            print(result.stdout, end="")
            print(result.stderr, end="")
            return result.returncode

        package_root = temp_root / identity.name / identity.version
        _, validated_tree = validate_package_payload(package_root, identity)
        archive_path = Path(tmp_dir) / "package.tar.gz"
        with archive_path.open("xb") as archive_file:
            write_package_archive(package_root, archive_file, expected_tree=validated_tree)
        payload = http_put_archive(
            args.endpoint.archive(identity, force=args.force),
            args.token,
            archive_path,
            args.timeout_seconds,
        )
        status = payload.get("status")
        if status not in {"published", "unchanged", "replaced"}:
            raise RegistryResourceError("registry publish response has an invalid status")
        print(f"{status}: {identity.source_hint}")
    return 0


def command_fetch(args: argparse.Namespace) -> int:
    project = Path(args.project).absolute()
    binary = args.nebula_binary
    registry_path = registry_root_for(
        project if project.is_dir() else project.parent, args.registry_root
    )
    registry = RegistryRoot(registry_path)
    manifest_path = manifest_path_for(project)
    mirror_dependency_closure(
        args.endpoint,
        args.token,
        manifest_path,
        registry,
        args.timeout_seconds,
    )

    env = nebula_child_environment(NEBULA_REGISTRY_ROOT=str(registry.path))
    result = run_nebula(
        binary,
        ["fetch", str(project)],
        cwd=project.parent if project.is_file() else project,
        env=env,
    )
    print(result.stdout, end="")
    print(result.stderr, end="")
    return result.returncode


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Nebula hosted registry client")
    parser.add_argument(
        "--server", default=os.environ.get("NEBULA_REGISTRY_URL"), help="Hosted registry base URL"
    )
    parser.add_argument(
        "--token", default=os.environ.get("NEBULA_REGISTRY_TOKEN"), help="Bearer token"
    )
    parser.add_argument("--nebula-binary", default=os.environ.get("NEBULA_BINARY", "nebula"))
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=default_timeout_seconds(),
        help="HTTP timeout for registry requests",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)
    list_parser = subparsers.add_parser("list", help="List packages")
    list_parser.add_argument("--query", default="")
    list_parser.set_defaults(func=command_list)

    search_parser = subparsers.add_parser("search", help="Search packages")
    search_parser.add_argument("query")
    search_parser.set_defaults(func=command_search)

    mirror_parser = subparsers.add_parser("mirror", help="Mirror a package into a local registry root")
    mirror_parser.add_argument("name")
    mirror_parser.add_argument("version")
    mirror_parser.add_argument("--out-root", required=True)
    mirror_parser.add_argument("--force", action="store_true")
    mirror_parser.set_defaults(func=command_mirror)

    push_parser = subparsers.add_parser("push", help="Publish a project to a hosted registry")
    push_parser.add_argument("project")
    push_parser.add_argument("--force", action="store_true")
    push_parser.set_defaults(func=command_push)

    fetch_parser = subparsers.add_parser(
        "fetch", help="Mirror remote exact-version deps, then run nebula fetch"
    )
    fetch_parser.add_argument("project")
    fetch_parser.add_argument("--registry-root")
    fetch_parser.set_defaults(func=command_fetch)

    args = parser.parse_args()
    if not args.server:
        parser.error("--server or NEBULA_REGISTRY_URL is required")
    try:
        args.endpoint = RegistryEndpoint.parse(args.server)
        args.token = validate_token(args.token)
    except RegistryContractError as exc:
        parser.error(str(exc))
    if (
        not math.isfinite(args.timeout_seconds)
        or args.timeout_seconds <= 0
        or args.timeout_seconds > MAX_TIMEOUT_SECONDS
    ):
        parser.error(f"--timeout-seconds must be finite and in (0, {MAX_TIMEOUT_SECONDS:g}]")
    return args


def _http_error_text(exc: error.HTTPError, token: str | None) -> str:
    try:
        expected = optional_content_length(exc.headers, maximum=MAX_JSON_BYTES)
        body = read_bounded(exc, maximum=MAX_JSON_BYTES, expected_length=expected)
        text = body.decode("utf-8", errors="replace").strip()
    except RegistryResourceError as body_error:
        text = f"{exc.reason}; registry error body unavailable: {body_error}"
    rendered = text or str(exc.reason)
    if token is not None:
        rendered = rendered.replace(token, "<redacted>")
    return rendered


def main() -> int:
    args: argparse.Namespace | None = None
    try:
        args = parse_args()
        return args.func(args)
    except error.HTTPError as exc:
        print(_http_error_text(exc, args.token if args is not None else None))
        return 1
    except (
        error.URLError,
        TimeoutError,
        RegistryContractError,
        RegistryArchiveError,
        RegistryLimitError,
        RegistryResourceError,
        RegistryBusyError,
        RegistryCleanupError,
        RegistryConflictError,
        RegistryContainmentError,
        RegistryRollbackError,
        RegistryTransactionError,
        OSError,
    ) as exc:
        print(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
