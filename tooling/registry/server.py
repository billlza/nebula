#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import os
import stat
import sys
import tempfile
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from registry_archive import extract_package_archive, write_package_archive
from registry_contract import (
    PackageIdentity,
    RegistryContractError,
    authorization_matches,
    decode_route_identity,
    is_loopback_bind_host,
    validate_package_contract_files,
    validate_package_name,
    validate_token,
    validate_version,
)
from registry_resources import (
    IO_CHUNK_BYTES,
    MAX_ARCHIVE_BYTES,
    MAX_JSON_BYTES,
    RegistryArchiveError,
    RegistryLimitError,
    RegistryResourceError,
    copy_bounded,
    parse_content_length,
)
from registry_server_runtime import (
    MAX_CONCURRENT_REQUESTS,
    MAX_REQUEST_HEADER_BYTES,
    RegistryServer,
    RequestHeaderGuardMixin,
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
MAX_LIST_ENTRIES = 10_000


@dataclass
class ListingBudget:
    remaining: int = MAX_LIST_ENTRIES

    def consume(self) -> None:
        if self.remaining <= 0:
            raise RegistryLimitError("registry listing exceeds the 10000-entry limit")
        self.remaining -= 1


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(body) > MAX_JSON_BYTES:
        raise RegistryLimitError("JSON response exceeds the 1 MiB limit")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _is_reparse(status: os.stat_result) -> bool:
    attributes = getattr(status, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _require_plain_directory(path: Path) -> None:
    status = path.lstat()
    if stat.S_ISLNK(status.st_mode) or _is_reparse(status) or not stat.S_ISDIR(status.st_mode):
        raise RegistryContainmentError(f"registry entry is not a plain directory: {path}")


class RegistryHandler(RequestHeaderGuardMixin, BaseHTTPRequestHandler):
    server: RegistryServer
    server_version = "NebulaRegistry/0.2"
    sys_version = ""

    def do_GET(self) -> None:
        self._run_boundary(self._do_GET)

    def do_PUT(self) -> None:
        self._run_boundary(self._do_PUT)

    def _do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path == "/healthz":
            json_response(self, HTTPStatus.OK, {"status": "ok"})
            return
        if not self._authorize():
            return
        if parsed.path == "/v1/packages":
            self._handle_list(parse_qs(parsed.query, keep_blank_values=True))
            return
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) == 3 and parts[:2] == ["v1", "packages"]:
            name = decode_route_identity(parts[2], "0").name
            self._handle_versions(name)
            return
        if len(parts) == 5 and parts[:2] == ["v1", "packages"] and parts[4] == "archive":
            self._handle_archive(decode_route_identity(parts[2], parts[3]))
            return
        json_response(self, HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _do_PUT(self) -> None:
        if not self._authorize():
            return
        parsed = urlsplit(self.path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) == 5 and parts[:2] == ["v1", "packages"] and parts[4] == "archive":
            identity = decode_route_identity(parts[2], parts[3])
            self._handle_publish(identity, parse_qs(parsed.query, keep_blank_values=True))
            return
        json_response(self, HTTPStatus.NOT_FOUND, {"error": "not found"})

    def log_message(self, format: str, *args: object) -> None:
        return

    def _run_boundary(self, operation) -> None:
        try:
            operation()
        except RegistryLimitError as exc:
            json_response(self, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": str(exc)})
        except RegistryConflictError as exc:
            json_response(self, HTTPStatus.CONFLICT, {"error": str(exc)})
        except RegistryBusyError as exc:
            json_response(self, HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
        except (RegistryContractError, RegistryArchiveError, RegistryResourceError) as exc:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except (
            RegistryCleanupError,
            RegistryContainmentError,
            RegistryRollbackError,
            RegistryTransactionError,
        ) as exc:
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
        except (TimeoutError, OSError) as exc:
            json_response(
                self,
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"registry I/O failed: {type(exc).__name__}"},
            )

    def _authorize(self) -> bool:
        if authorization_matches(self.headers, self.server.token):
            return True
        json_response(self, HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
        return False

    def _handle_list(self, query: dict[str, list[str]]) -> None:
        unknown = set(query) - {"q"}
        if unknown or len(query.get("q", [""])) != 1:
            raise RegistryContractError("package list query is invalid")
        needle = query.get("q", [""])[0].strip().lower()
        if len(needle.encode("utf-8")) > 1024:
            raise RegistryLimitError("package query exceeds the 1024-byte limit")

        packages: list[dict[str, Any]] = []
        budget = ListingBudget()
        package_entries = self._bounded_entries(self.server.registry.path, budget)
        for package_entry in package_entries:
            entry_status = package_entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(entry_status.st_mode) or _is_reparse(entry_status):
                raise RegistryContainmentError("registry root entry is a link or reparse point")
            if package_entry.name.startswith("."):
                if not (stat.S_ISDIR(entry_status.st_mode) or stat.S_ISREG(entry_status.st_mode)):
                    raise RegistryContainmentError("registry root entry is not a plain file or directory")
                continue
            if stat.S_ISREG(entry_status.st_mode):
                continue
            if not stat.S_ISDIR(entry_status.st_mode):
                raise RegistryContainmentError("registry package entry is not a plain directory")
            name = validate_package_name(package_entry.name)
            if needle and needle not in name.lower():
                continue
            versions = self._stored_versions(name, budget)
            packages.append({"name": name, "versions": versions})
        json_response(self, HTTPStatus.OK, {"packages": packages})

    def _stored_versions(
        self, name: str, budget: ListingBudget | None = None
    ) -> list[str]:
        budget = budget or ListingBudget()
        package_dir = self.server.registry.package_name_root(name)
        if not package_dir.exists():
            return []
        _require_plain_directory(package_dir)
        versions: list[str] = []
        version_entries = self._bounded_entries(package_dir, budget)
        for version_entry in version_entries:
            entry_status = version_entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(entry_status.st_mode) or _is_reparse(entry_status):
                raise RegistryContainmentError("registry version entry is a link or reparse point")
            if not stat.S_ISDIR(entry_status.st_mode):
                raise RegistryContainmentError("registry version entry is not a plain directory")
            version = validate_version(version_entry.name)
            identity = PackageIdentity(name, version)
            with self.server.registry.lock(identity, exclusive=False):
                validate_package_contract_files(Path(version_entry.path), identity)
            versions.append(version)
        return versions

    def _bounded_entries(
        self, directory: Path, budget: ListingBudget
    ) -> list[os.DirEntry[str]]:
        out: list[os.DirEntry[str]] = []
        with os.scandir(directory) as entries:
            for entry in entries:
                budget.consume()
                out.append(entry)
        out.sort(key=lambda entry: entry.name)
        return out

    def _handle_versions(self, name: str) -> None:
        versions = self._stored_versions(name)
        if not versions:
            json_response(self, HTTPStatus.NOT_FOUND, {"error": f"package not found: {name}"})
            return
        json_response(self, HTTPStatus.OK, {"name": name, "versions": versions})

    def _handle_archive(self, identity: PackageIdentity) -> None:
        with self.server.registry.lock(identity, exclusive=False):
            package_root = self.server.registry.package_path(identity)
            if not package_root.exists():
                json_response(
                    self,
                    HTTPStatus.NOT_FOUND,
                    {"error": f"package not found: {identity.source_hint}"},
                )
                return
            validate_package_contract_files(package_root, identity)
            with tempfile.TemporaryFile(mode="w+b") as archive_file:
                size = write_package_archive(package_root, archive_file)
                archive_file.seek(0)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/gzip")
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while True:
                    chunk = archive_file.read(IO_CHUNK_BYTES)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

    def _handle_publish(
        self, identity: PackageIdentity, query: dict[str, list[str]]
    ) -> None:
        unknown = set(query) - {"force"}
        force_values = query.get("force", ["0"])
        if unknown or len(force_values) != 1 or force_values[0] not in {"0", "1"}:
            raise RegistryContractError("publish query is invalid")
        force = force_values[0] == "1"
        content_types = self.headers.get_all("Content-Type", [])
        if len(content_types) != 1:
            raise RegistryContractError("publish request must contain one content-type")
        media_type = content_types[0].split(";", 1)[0].strip().lower()
        if media_type != "application/gzip":
            raise RegistryContractError("publish content-type must be application/gzip")
        if self.headers.get_all("Transfer-Encoding", []):
            raise RegistryContractError("publish transfer-encoding is not supported")
        try:
            length = parse_content_length(self.headers, maximum=MAX_ARCHIVE_BYTES)
        except RegistryResourceError as exc:
            if str(exc) == "missing content-length":
                json_response(self, HTTPStatus.LENGTH_REQUIRED, {"error": str(exc)})
                return
            raise

        with self.server.registry.transaction(identity, force=force) as transaction:
            if transaction.archive_path is None or transaction.payload_root is None:
                raise RegistryTransactionError("registry publish transaction did not initialize")
            with transaction.archive_path.open("xb") as output:
                copy_bounded(
                    self.rfile,
                    output,
                    maximum=MAX_ARCHIVE_BYTES,
                    expected_length=length,
                )
            with transaction.archive_path.open("rb") as archive_file:
                tree = extract_package_archive(archive_file, transaction.payload_root)
            validate_package_contract_files(transaction.payload_root, identity)
            committed = transaction.commit(tree)

        status = HTTPStatus.OK if committed.status == "unchanged" else HTTPStatus.CREATED
        json_response(
            self,
            status,
            {
                "status": committed.status,
                "package": identity.name,
                "version": identity.version,
            },
        )


def serve(args: argparse.Namespace) -> int:
    token = validate_token(args.token)
    validate_bind_policy(args.host, args.allow_insecure_non_loopback)
    registry = RegistryRoot(Path(args.root))
    port_file = Path(args.port_file).absolute() if args.port_file else None
    server = RegistryServer(
        (args.host, args.port),
        RegistryHandler,
        registry=registry,
        token=token,
        port_file=port_file,
        request_timeout_seconds=args.timeout_seconds,
    )
    try:
        if args.announce_ready:
            print(
                json.dumps({"event": "registry_listening", "port": server.server_port}),
                file=sys.stderr,
                flush=True,
            )
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


def validate_bind_policy(host: str, allow_insecure_non_loopback: bool) -> None:
    if not is_loopback_bind_host(host) and not allow_insecure_non_loopback:
        raise RegistryContractError(
            "the plain HTTP registry server is restricted to loopback; use a loopback TLS "
            "terminator or explicitly pass --allow-insecure-non-loopback"
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Nebula hosted registry service")
    subparsers = parser.add_subparsers(dest="command", required=True)
    serve_parser = subparsers.add_parser("serve", help="Serve a hosted registry over HTTP")
    serve_parser.add_argument("--root", required=True, help="Registry root directory")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8080)
    serve_parser.add_argument("--port-file", help="Atomically write the chosen port to this file")
    serve_parser.add_argument(
        "--announce-ready",
        action="store_true",
        help="Emit a JSON listening event on stderr after publishing any requested port file",
    )
    serve_parser.add_argument(
        "--token", default=os.environ.get("NEBULA_REGISTRY_TOKEN"), help="Bearer token required for API access"
    )
    serve_parser.add_argument("--timeout-seconds", type=float, default=15.0)
    serve_parser.add_argument(
        "--allow-insecure-non-loopback",
        action="store_true",
        help="permit cleartext non-loopback serving only inside a separately protected network",
    )
    serve_parser.set_defaults(func=serve)
    args = parser.parse_args()
    if args.port < 0 or args.port > 65535:
        parser.error("--port must be between 0 and 65535")
    if (
        not math.isfinite(args.timeout_seconds)
        or args.timeout_seconds <= 0
        or args.timeout_seconds > MAX_TIMEOUT_SECONDS
    ):
        parser.error(f"--timeout-seconds must be finite and in (0, {MAX_TIMEOUT_SECONDS:g}]")
    try:
        args.token = validate_token(args.token)
    except RegistryContractError as exc:
        parser.error(str(exc))
    return args


def main() -> int:
    try:
        args = parse_args()
        return args.func(args)
    except (
        RegistryContractError,
        RegistryCleanupError,
        RegistryContainmentError,
        RegistryRollbackError,
        RegistryTransactionError,
        OSError,
    ) as exc:
        print(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
