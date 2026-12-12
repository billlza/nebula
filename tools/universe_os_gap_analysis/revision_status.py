"""Strict exclusion-aware parsing for ``git status --porcelain=v1 -z``."""

from __future__ import annotations

from collections.abc import Sequence

from .models import ExcludedPath, RepositoryPath
from .revision_types import RevisionBindingError


_ALLOWED_STATUS_BYTES = frozenset(b" MTADRCU?!m")
_SECOND_PATH_STATUS_BYTES = frozenset(b"RC")


def status_is_clean(
    status: bytes,
    excluded_paths: Sequence[ExcludedPath],
) -> bool:
    """Return whether every status entry is under a validated exclusion.

    Rename and copy entries contain two NUL-delimited paths. They are excluded
    only when *both* endpoints are below one of the exact excluded roots, so a
    move across the repository/output boundary remains dirty.
    """

    if not isinstance(status, bytes):
        raise TypeError("status must be bytes")
    exclusions = tuple(excluded_paths)
    if not all(isinstance(item, ExcludedPath) for item in exclusions):
        raise TypeError("excluded_paths must contain ExcludedPath values")
    if not status:
        return True
    if not status.endswith(b"\0"):
        _malformed("Git status output is not NUL-terminated")

    prefixes = tuple(str(item.path).encode("utf-8") for item in exclusions)
    fields = status[:-1].split(b"\0")
    index = 0
    clean = True
    while index < len(fields):
        record = fields[index]
        if len(record) < 4 or record[2:3] != b" ":
            _malformed("Git status entry has an invalid header")
        codes = record[:2]
        if any(code not in _ALLOWED_STATUS_BYTES for code in codes):
            _malformed("Git status entry has an unknown state code")
        if codes == b"  ":
            _malformed("Git status entry has no state code")

        paths = [record[3:]]
        if not paths[0]:
            _malformed("Git status entry has an empty path")
        if any(code in _SECOND_PATH_STATUS_BYTES for code in codes):
            index += 1
            if index >= len(fields) or not fields[index]:
                _malformed("Git rename/copy entry has no second path")
            paths.append(fields[index])

        for path in paths:
            _validate_path(path)
        if not all(_under_any(path, prefixes) for path in paths):
            clean = False
        index += 1
    return clean


def _validate_path(path: bytes) -> None:
    try:
        text = path.decode("utf-8", errors="strict")
        RepositoryPath(text)
    except (UnicodeError, TypeError, ValueError) as error:
        raise RevisionBindingError(
            "REV-STATUS-PARSE",
            "Git status returned a non-UTF-8 or unsafe path",
            operation="parse-git-status",
        ) from error
    if text.encode("utf-8") != path:
        _malformed("Git status returned a non-canonical path")


def _under_any(path: bytes, prefixes: tuple[bytes, ...]) -> bool:
    return any(path == prefix or path.startswith(prefix + b"/") for prefix in prefixes)


def _malformed(message: str) -> None:
    raise RevisionBindingError(
        "REV-STATUS-PARSE", message, operation="parse-git-status"
    )


__all__ = ["status_is_clean"]
