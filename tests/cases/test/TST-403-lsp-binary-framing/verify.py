"""Exercise exact LSP byte framing for both stdio and replay-file input."""

import json
import os
import re
import subprocess
from pathlib import Path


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


def check(driver: list[str], packet: bytes) -> None:
    payload = Path("messages.lsp")
    payload.write_bytes(packet)
    for source in ("pipe", "file"):
        run = subprocess.run(
            [*driver, "lsp", *([str(payload)] if source == "file" else [])],
            input=packet if source == "pipe" else b"",
            capture_output=True,
            timeout=30,
            check=True,
        )
        replies = responses(run.stdout)
        if [r.get("id") for r in replies] != ["init-α🪐", 2]:
            raise AssertionError(f"unexpected response ids for {source}: {replies!r}")
        if any(
            r.get("jsonrpc") != "2.0" or "result" not in r or "error" in r
            for r in replies
        ):
            raise AssertionError(f"unsuccessful LSP response for {source}: {replies!r}")
        if (
            "capabilities" not in replies[0]["result"]
            or replies[1]["result"] is not None
        ):
            raise AssertionError(
                f"unexpected initialize or shutdown result for {source}"
            )
        print(f"lsp-binary-{source}-ok")


def main() -> None:
    packet = b"".join(
        frame(obj)
        for obj in (
            {"jsonrpc": "2.0", "id": "init-α🪐", "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "shutdown"},
            {"jsonrpc": "2.0", "method": "exit"},
        )
    )
    check([os.environ["NEBULA_BINARY"]], packet)


if __name__ == "__main__":
    main()
