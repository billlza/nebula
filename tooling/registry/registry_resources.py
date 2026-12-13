from __future__ import annotations

import io
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, BinaryIO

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


def _content_length(raw: str, maximum: int, *, response: bool) -> int:
    if not raw or not raw.isascii() or not raw.isdecimal():
        if response:
            raise RegistryResourceError("response content-length is invalid")
        raise RegistryResourceError("content-length must be a non-negative decimal integer")

    # Compare decimal magnitudes before int() to stay within Python's conversion limit.
    digits = raw.lstrip("0") or "0"
    bound = str(maximum)
    if maximum < 0 or (len(digits), digits) > (len(bound), bound):
        context = "response" if response else "request body"
        raise RegistryLimitError(f"{context} exceeds the {maximum}-byte limit")
    return int(digits, 10)


def parse_content_length(headers: Any, *, maximum: int = MAX_ARCHIVE_BYTES) -> int:
    values = headers.get_all("Content-Length", [])
    if len(values) == 0:
        raise RegistryResourceError("missing content-length")
    if len(values) != 1:
        raise RegistryResourceError("request must contain exactly one content-length")
    return _content_length(values[0].strip(), maximum, response=False)


def optional_content_length(headers: Any, *, maximum: int) -> int | None:
    values = headers.get_all("Content-Length", [])
    if len(values) == 0:
        return None
    if len(values) != 1:
        raise RegistryResourceError("response must contain at most one content-length")
    return _content_length(values[0].strip(), maximum, response=True)


def _write_chunk(destination: BinaryIO, chunk: bytes) -> None:
    remaining: bytes | memoryview = chunk
    while remaining:
        count = destination.write(remaining)
        if (
            not isinstance(count, int)
            or isinstance(count, bool)
            or not 0 < count <= len(remaining)
        ):
            raise RegistryResourceError("stream destination returned an invalid write count")
        if count == len(remaining):
            return
        remaining = memoryview(remaining)[count:]


def _transfer(
    source: BinaryIO,
    destination: BinaryIO,
    maximum: int,
    expected_length: int | None,
    *,
    framed: bool,
) -> int:
    if maximum < 0 or (expected_length is not None and expected_length < 0):
        raise RegistryResourceError("stream lengths must be non-negative")
    if expected_length is not None and expected_length > maximum:
        raise RegistryLimitError(f"stream exceeds the {maximum}-byte limit")

    # Framed requests share a connection with the next message. Only standalone
    # streams can read one extra byte to distinguish an exact fit from overflow.
    limit = expected_length if expected_length is not None else maximum
    stop = limit if framed else limit + 1
    total = 0
    while total < stop:
        size = min(IO_CHUNK_BYTES, stop - total)
        chunk = source.read(size)
        if chunk is None:
            raise RegistryResourceError("stream source would block")
        if not chunk:
            break
        if len(chunk) > size:
            raise RegistryResourceError("stream source returned more bytes than requested")
        if total + len(chunk) > maximum:
            raise RegistryLimitError(f"stream exceeds the {maximum}-byte limit")
        if total + len(chunk) > limit:
            raise RegistryResourceError(f"stream exceeds the expected {limit} bytes")
        _write_chunk(destination, chunk)
        total += len(chunk)
    if expected_length is not None and total != expected_length:
        raise RegistryResourceError(
            f"stream ended after {total} bytes; expected exactly {expected_length}"
        )
    return total


def copy_bounded(
    source: BinaryIO,
    destination: BinaryIO,
    *,
    maximum: int,
    expected_length: int | None = None,
) -> int:
    return _transfer(
        source, destination, maximum, expected_length, framed=expected_length is not None
    )


def read_bounded(source: BinaryIO, *, maximum: int, expected_length: int | None = None) -> bytes:
    with io.BytesIO() as output:
        _transfer(source, output, maximum, expected_length, framed=False)
        return output.getvalue()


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
