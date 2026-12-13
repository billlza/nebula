"""Encode and validate LSP frames over actual stdio pipes and replay files."""

import json
import re


def message(method: str, number: str | int | None = None, **params: object) -> dict:
    value = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        value["id"] = number
    return value


def frame(message: dict) -> bytes:
    # CRLF between JSON tokens counts as two bytes, just as in a request file.
    body = (
        json.dumps(message, ensure_ascii=False, indent=2).replace("\n", "\r\n").encode()
    )
    return f"Content-Length: {len(body)}\r\n\r\n".encode() + body


def responses(data: bytes) -> list[dict]:
    decoded = []
    while data:
        match = re.match(rb"Content-Length: ([0-9]+)\r\n\r\n", data)
        if not match:
            raise AssertionError(f"invalid LSP frame delimiter: {data[:48]!r}")
        size = int(match.group(1))
        data = data[match.end() :]
        if len(data) < size:
            raise AssertionError(f"truncated response ({len(data)} of {size} bytes)")
        decoded.append(json.loads(data[:size].decode("utf-8")))
        data = data[size:]
    return decoded
