#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, BinaryIO, Iterable


MAX_JSON_BYTES = 1 * 1024 * 1024
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 10_000
MAX_ARCHIVE_FILE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_EXPANDED_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_PATH_BYTES = 1024
MAX_ARCHIVE_COMPONENT_BYTES = 255
MAX_CLOSURE_PACKAGES = 1024
MAX_DEPENDENCIES_PER_MANIFEST = 256
IO_CHUNK_BYTES = 64 * 1024

class RegistryResourceError(RuntimeError):
    """A registry resource could not be read or represented safely."""


class RegistryLimitError(RegistryResourceError):
    """A bounded registry resource exceeded its declared limit."""


class RegistryArchiveError(RegistryResourceError):
    """A package archive violated the portable archive contract."""


def parse_content_length(headers: Any, *, maximum: int = MAX_ARCHIVE_BYTES) -> int:
    values = headers.get_all("Content-Length", [])
    if len(values) == 0:
        raise RegistryResourceError("missing content-length")
    if len(values) != 1:
        raise RegistryResourceError("request must contain exactly one content-length")
    raw = values[0].strip()
    if not raw or not raw.isascii() or not raw.isdecimal():
        raise RegistryResourceError("content-length must be a non-negative decimal integer")
    length = int(raw, 10)
    if length > maximum:
        raise RegistryLimitError(f"request body exceeds the {maximum}-byte limit")
    return length


def optional_content_length(headers: Any, *, maximum: int) -> int | None:
    values = headers.get_all("Content-Length", [])
    if len(values) == 0:
        return None
    if len(values) != 1:
        raise RegistryResourceError("response must contain at most one content-length")
    raw = values[0].strip()
    if not raw or not raw.isascii() or not raw.isdecimal():
        raise RegistryResourceError("response content-length is invalid")
    length = int(raw, 10)
    if length > maximum:
        raise RegistryLimitError(f"response exceeds the {maximum}-byte limit")
    return length


def copy_bounded(
    source: BinaryIO,
    destination: BinaryIO,
    *,
    maximum: int,
    expected_length: int | None = None,
) -> int:
    total = 0
    while True:
        if expected_length is not None:
            remaining = expected_length - total
            if remaining == 0:
                break
            chunk = source.read(min(IO_CHUNK_BYTES, remaining))
        else:
            chunk = source.read(IO_CHUNK_BYTES)
        if not chunk:
            break
        if total > maximum - len(chunk):
            raise RegistryLimitError(f"stream exceeds the {maximum}-byte limit")
        destination.write(chunk)
        total += len(chunk)
    if expected_length is not None and total != expected_length:
        raise RegistryResourceError(
            f"stream ended after {total} bytes; expected exactly {expected_length}"
        )
    return total


def read_bounded(source: BinaryIO, *, maximum: int, expected_length: int | None = None) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = source.read(min(IO_CHUNK_BYTES, maximum - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > maximum:
            raise RegistryLimitError(f"stream exceeds the {maximum}-byte limit")
        chunks.append(chunk)
    if expected_length is not None and total != expected_length:
        raise RegistryResourceError(
            f"stream ended after {total} bytes; expected exactly {expected_length}"
        )
    return b"".join(chunks)


def read_json_response(response: Any) -> dict[str, Any]:
    expected = optional_content_length(response.headers, maximum=MAX_JSON_BYTES)
    data = read_bounded(response, maximum=MAX_JSON_BYTES, expected_length=expected)
    try:
        payload = json.loads(data.decode("utf-8", errors="strict"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise RegistryResourceError("registry returned invalid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise RegistryResourceError("registry JSON response must be an object")
    return payload


def copy_http_response(response: Any, destination: BinaryIO, *, maximum: int) -> int:
    expected = optional_content_length(response.headers, maximum=maximum)
    return copy_bounded(
        response,
        destination,
        maximum=maximum,
        expected_length=expected,
    )


def iter_file_chunks(path: Path) -> Iterable[bytes]:
    with path.open("rb") as source:
        while True:
            chunk = source.read(IO_CHUNK_BYTES)
            if not chunk:
                return
            yield chunk
