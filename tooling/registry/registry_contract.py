#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping
from urllib import error, request
from urllib.parse import SplitResult, quote, unquote_to_bytes, urljoin, urlsplit, urlunsplit

try:
    import tomllib
except ModuleNotFoundError as exc:  # pragma: no cover - guarded by the CLI preflight
    raise SystemExit(
        "nebula hosted registry requires Python 3.11+ (or set PYTHON to a compatible interpreter)"
    ) from exc

if TYPE_CHECKING:
    from registry_archive import TreeSnapshot


MAX_IDENTITY_BYTES = 128
MAX_TOKEN_BYTES = 4096

_PACKAGE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,127}\Z")
_DEPENDENCY_ALIAS = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}\Z")
_VERSION = re.compile(r"[0-9a-z][0-9a-z._+-]{0,127}\Z")
_BEARER_TOKEN = re.compile(r"[A-Za-z0-9._~+/-]+=*\Z")
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


class RegistryContractError(ValueError):
    """An external registry value violated the portable registry contract."""


def _ascii_size(value: str, subject: str) -> int:
    try:
        return len(value.encode("ascii"))
    except UnicodeEncodeError as exc:
        raise RegistryContractError(f"{subject} must contain ASCII characters only") from exc


def _reject_windows_reserved_component(value: str, subject: str) -> None:
    if value.endswith((".", " ")):
        raise RegistryContractError(f"{subject} must not end with a dot or space")
    base = value.rstrip(" .").split(".", 1)[0].upper()
    if base in _WINDOWS_RESERVED:
        raise RegistryContractError(f"{subject} is not portable across supported hosts")


def validate_package_name(value: object) -> str:
    if not isinstance(value, str):
        raise RegistryContractError("package name must be a string")
    if _ascii_size(value, "package name") > MAX_IDENTITY_BYTES or not _PACKAGE_NAME.fullmatch(value):
        raise RegistryContractError(
            "package name must match [a-z0-9][a-z0-9_-]{0,127}"
        )
    if value == "std":
        raise RegistryContractError("package name `std` is reserved")
    _reject_windows_reserved_component(value, "package name")
    return value


def validate_dependency_alias(value: object, *, exact_version: bool = False) -> str:
    if exact_version:
        package_name = validate_package_name(value)
        if not _DEPENDENCY_ALIAS.fullmatch(package_name):
            raise RegistryContractError(
                "exact-version dependency alias must also be a Nebula identifier"
            )
        return package_name
    if not isinstance(value, str):
        raise RegistryContractError("dependency alias must be a string")
    if _ascii_size(value, "dependency alias") > MAX_IDENTITY_BYTES or not _DEPENDENCY_ALIAS.fullmatch(value):
        raise RegistryContractError(
            "dependency alias must match [A-Za-z_][A-Za-z0-9_]{0,127}"
        )
    if value == "std":
        raise RegistryContractError("dependency alias `std` is reserved")
    return value


def validate_version(value: object) -> str:
    if not isinstance(value, str):
        raise RegistryContractError("package version must be a string")
    if _ascii_size(value, "package version") > MAX_IDENTITY_BYTES or not _VERSION.fullmatch(value):
        raise RegistryContractError(
            "package version must match [0-9a-z][0-9a-z._+-]{0,127}"
        )
    _reject_windows_reserved_component(value, "package version")
    return value


@dataclass(frozen=True, order=True)
class PackageIdentity:
    name: str
    version: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", validate_package_name(self.name))
        object.__setattr__(self, "version", validate_version(self.version))

    @property
    def source_hint(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def lock_name(self) -> str:
        # The digest is a bounded lock-file mapping, not a package authenticity claim.
        digest = hashlib.sha256(self.source_hint.encode("ascii")).hexdigest()
        return f"{digest}.lock"


def decode_route_identity(name_component: str, version_component: str) -> PackageIdentity:
    return PackageIdentity(
        _decode_route_component(name_component, "package name"),
        _decode_route_component(version_component, "package version"),
    )


def _decode_route_component(component: str, subject: str) -> str:
    try:
        decoded = unquote_to_bytes(component).decode("ascii", errors="strict")
    except UnicodeError as exc:
        raise RegistryContractError(f"encoded {subject} must be ASCII") from exc
    # Identity validation rejects a residual '%' so double encoding is not interpreted twice.
    return decoded


def encoded_identity_path(identity: PackageIdentity) -> str:
    return f"{quote(identity.name, safe='')}/{quote(identity.version, safe='')}"


def read_toml_bytes(data: bytes, *, subject: str) -> dict[str, Any]:
    try:
        text = data.decode("utf-8", errors="strict")
        payload = tomllib.loads(text)
    except (UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise RegistryContractError(f"{subject} is not valid UTF-8 TOML") from exc
    if not isinstance(payload, dict):
        raise RegistryContractError(f"{subject} must be a TOML table")
    return payload


def manifest_identity(manifest: Mapping[str, Any]) -> PackageIdentity:
    package = manifest.get("package")
    if not isinstance(package, Mapping):
        raise RegistryContractError("package manifest must contain a [package] table")
    if "name" not in package or "version" not in package:
        raise RegistryContractError("package manifest must declare package.name and package.version")
    return PackageIdentity(package["name"], package["version"])


def validate_manifest_contract(
    manifest: Mapping[str, Any], expected: PackageIdentity
) -> list[PackageIdentity]:
    actual = manifest_identity(manifest)
    if actual != expected:
        raise RegistryContractError("archive package identity does not match the requested identity")

    dependencies = manifest.get("dependencies", {})
    if not isinstance(dependencies, Mapping):
        raise RegistryContractError("manifest [dependencies] must be a table")

    exact_dependencies: list[PackageIdentity] = []
    for alias_value, declaration in dependencies.items():
        if not isinstance(alias_value, str):
            raise RegistryContractError("dependency alias must be a string")
        if isinstance(declaration, str):
            alias = validate_dependency_alias(alias_value, exact_version=True)
            exact_dependencies.append(PackageIdentity(alias, declaration))
            continue
        validate_dependency_alias(alias_value)
        if not isinstance(declaration, Mapping):
            raise RegistryContractError(
                f"dependency {alias_value} must be an exact version or a git table"
            )
        if "path" in declaration or "installed" in declaration:
            raise RegistryContractError(
                f"hosted package dependency {alias_value} cannot use path or installed sources"
            )
        git = declaration.get("git")
        revision = declaration.get("rev")
        if not isinstance(git, str) or not git or not isinstance(revision, str) or not revision:
            raise RegistryContractError(
                f"hosted package dependency {alias_value} must declare non-empty git and rev strings"
            )
    return exact_dependencies


def validate_metadata_contract(metadata: Mapping[str, Any], expected: PackageIdentity) -> None:
    if metadata.get("schema_version") != 1:
        raise RegistryContractError("registry metadata schema_version must be 1")
    actual = PackageIdentity(metadata.get("name"), metadata.get("version"))
    if actual != expected:
        raise RegistryContractError("registry metadata identity does not match the requested identity")
    if metadata.get("source_kind") != "registry":
        raise RegistryContractError("registry metadata source_kind must be `registry`")
    if metadata.get("source_hint") != expected.source_hint:
        raise RegistryContractError("registry metadata source_hint does not match package identity")


def validate_package_contract_files(root: Path, expected: PackageIdentity) -> list[PackageIdentity]:
    from registry_archive import read_plain_file_bounded
    from registry_resources import (
        MAX_DEPENDENCIES_PER_MANIFEST,
        MAX_JSON_BYTES,
        RegistryLimitError,
    )

    manifest = read_toml_bytes(
        read_plain_file_bounded(root / "nebula.toml", maximum=MAX_JSON_BYTES),
        subject="nebula.toml",
    )
    metadata = read_toml_bytes(
        read_plain_file_bounded(root / "nebula-package.toml", maximum=MAX_JSON_BYTES),
        subject="nebula-package.toml",
    )
    dependencies = validate_manifest_contract(manifest, expected)
    if len(dependencies) > MAX_DEPENDENCIES_PER_MANIFEST:
        raise RegistryLimitError("package manifest exceeds the dependency limit")
    validate_metadata_contract(metadata, expected)
    return dependencies


def validate_package_root(
    root: Path, expected: PackageIdentity
) -> tuple[list[PackageIdentity], "TreeSnapshot"]:
    # The import remains local so the identity/URL module does not own archive traversal.
    from registry_archive import snapshot_tree

    tree = snapshot_tree(root)
    dependencies = validate_package_contract_files(root, expected)
    return dependencies, tree


def validate_token(token: object | None) -> str | None:
    if token is None or token == "":
        return None
    if not isinstance(token, str):
        raise RegistryContractError("registry token must be a string")
    try:
        encoded = token.encode("ascii")
    except UnicodeEncodeError as exc:
        raise RegistryContractError("registry token must contain ASCII characters only") from exc
    if len(encoded) > MAX_TOKEN_BYTES:
        raise RegistryContractError("registry token exceeds the 4096-byte limit")
    if not _BEARER_TOKEN.fullmatch(token):
        raise RegistryContractError("registry token must use the visible bearer-token alphabet")
    return token


@dataclass(frozen=True)
class RegistryEndpoint:
    base_url: str

    @classmethod
    def parse(cls, raw: object) -> "RegistryEndpoint":
        if not isinstance(raw, str) or not raw:
            raise RegistryContractError("hosted registry URL is required")
        parsed = _validated_http_url(raw, subject="hosted registry URL", allow_query=False)
        if parsed.scheme.lower() == "http" and not is_loopback_bind_host(parsed.hostname or ""):
            raise RegistryContractError(
                "plain HTTP registry URLs are restricted to loopback; use HTTPS for remote registries"
            )
        path = parsed.path.rstrip("/")
        normalized = urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))
        return cls(normalized)

    def packages(self, *, query: str | None = None) -> str:
        url = f"{self.base_url}/v1/packages"
        if query is not None and query != "":
            url += f"?q={quote(query, safe='')}"
        return url

    def versions(self, name: str) -> str:
        return f"{self.base_url}/v1/packages/{quote(validate_package_name(name), safe='')}"

    def archive(self, identity: PackageIdentity, *, force: bool = False) -> str:
        url = f"{self.base_url}/v1/packages/{encoded_identity_path(identity)}/archive"
        return f"{url}?force=1" if force else url


def _validated_http_url(raw: str, *, subject: str, allow_query: bool) -> SplitResult:
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw):
        raise RegistryContractError(f"{subject} contains a control character")
    try:
        parsed = urlsplit(raw)
        _ = parsed.port
    except ValueError as exc:
        raise RegistryContractError(f"{subject} is malformed") from exc
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise RegistryContractError(f"{subject} must use an absolute http or https URL")
    if parsed.username is not None or parsed.password is not None:
        raise RegistryContractError(f"{subject} must not contain userinfo")
    if parsed.fragment:
        raise RegistryContractError(f"{subject} must not contain a fragment")
    if parsed.query and not allow_query:
        raise RegistryContractError(f"{subject} must not contain a query")
    return parsed


def _origin(parsed: SplitResult) -> tuple[str, str, int]:
    scheme = parsed.scheme.lower()
    default_port = 443 if scheme == "https" else 80
    return scheme, (parsed.hostname or "").lower(), parsed.port or default_port


class RegistryRedirectHandler(request.HTTPRedirectHandler):
    """Follow safe GET redirects without delegating registry credentials cross-origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        absolute = urljoin(req.full_url, newurl)
        current = _validated_http_url(req.full_url, subject="registry request URL", allow_query=True)
        destination = _validated_http_url(
            absolute, subject="registry redirect URL", allow_query=True
        )
        if current.scheme.lower() == "https" and destination.scheme.lower() == "http":
            raise error.HTTPError(
                absolute,
                code,
                "registry redirect refused an HTTPS to HTTP downgrade",
                headers,
                fp,
            )
        current_loopback = is_loopback_bind_host(current.hostname or "")
        destination_loopback = is_loopback_bind_host(destination.hostname or "")
        if current_loopback != destination_loopback:
            raise error.HTTPError(
                absolute,
                code,
                "registry redirect refused a loopback trust-boundary change",
                headers,
                fp,
            )
        if destination.scheme.lower() == "http" and not destination_loopback:
            raise error.HTTPError(
                absolute,
                code,
                "registry redirect refused remote plain HTTP",
                headers,
                fp,
            )
        redirected = super().redirect_request(req, fp, code, msg, headers, absolute)
        if redirected is not None and _origin(current) != _origin(destination):
            redirected.remove_header("Authorization")
        return redirected


class RegistryProxyHandler(request.ProxyHandler):
    """Bypass every configured proxy for contract-approved loopback HTTP."""

    def proxy_open(self, req, proxy, type):
        parsed = _validated_http_url(
            req.full_url,
            subject="registry request URL",
            allow_query=True,
        )
        if parsed.scheme.lower() == "http" and is_loopback_bind_host(parsed.hostname or ""):
            return None
        return super().proxy_open(req, proxy, type)


def registry_opener() -> request.OpenerDirector:
    return request.build_opener(RegistryProxyHandler(), RegistryRedirectHandler())


def registry_headers(token: str | None) -> dict[str, str]:
    token = validate_token(token)
    headers = {"User-Agent": "nebula-registry-client/0.2"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def authorization_matches(headers: Any, token: str | None) -> bool:
    token = validate_token(token)
    if token is None:
        return True
    values = headers.get_all("Authorization", [])
    if len(values) != 1:
        return False
    supplied = values[0]
    try:
        supplied_bytes = supplied.encode("ascii")
    except UnicodeEncodeError:
        return False
    if len(supplied_bytes) > MAX_TOKEN_BYTES + len("Bearer "):
        return False
    return hmac.compare_digest(supplied, f"Bearer {token}")


def is_loopback_bind_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def read_contract_file(path: Path, *, max_bytes: int) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError as exc:
        raise RegistryContractError(f"cannot read registry contract file: {path.name}") from exc
    if len(data) > max_bytes:
        raise RegistryContractError(f"registry contract file exceeds {max_bytes} bytes: {path.name}")
    return read_toml_bytes(data, subject=path.name)
