"""Check comment boundaries in the compiler, formatter and a live editor session."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses


def formatted(source: Path, text: bytes) -> bytes:
    source.write_bytes(text)
    command = [os.environ["NEBULA_BINARY"], "fmt", str(source)]
    subprocess.run(command, timeout=30, check=True)
    result = source.read_bytes()
    before = source.stat()
    subprocess.run(command, timeout=30, check=True)
    after = source.stat()
    if (
        source.read_bytes() != result
        or not os.path.samestat(before, after)
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise AssertionError("second formatting pass changed the file")
    return result


def check_layout(source: Path) -> None:
    literal = b'"// kept \\" /*\r\nstill inside literal */"'
    lines = [
        b"// before",
        b"fn main()->Void {",
        b"/* block",
        b"  line two */",
        b"print(" + literal + b") // after",
        b"}",
        b"// end",
    ]
    reference = formatted(source, b"\n".join(lines))
    if reference.count(literal) != 1 or b"\r" in reference.replace(literal, b""):
        raise AssertionError(
            "changed an embedded newline or emitted a noncanonical separator"
        )
    markers = [
        b"// before",
        b"/* block\n  line two */",
        literal,
        b"// after",
        b"// end",
    ]
    offsets = [reference.index(marker) for marker in markers]
    if offsets != sorted(offsets) or any(
        reference.count(marker) != 1 for marker in markers
    ):
        raise AssertionError("comments moved across a literal or were duplicated")
    for text in (
        b"\r\n".join(lines) + b"\r\n",
        b"\n".join(lines[:2]) + b"\n" + b"\r\n".join(lines[2:]),
    ):
        if formatted(source, text) != reference:
            raise AssertionError(
                "comment separators depended on the source line endings"
            )
    only = formatted(source, b"// first\r\n/* next\r\nlast */\r\n")
    if only != b"// first\n/* next\nlast */\n":
        raise AssertionError(f"comment-only file changed: {only!r}")


def check_incomplete(source: Path) -> None:
    text = "fn main() -> Void {}\n/* editing"
    source.write_bytes(text.encode())
    before = source.stat()
    for cmd in ("check", "fmt"):
        result = subprocess.run(
            [os.environ["NEBULA_BINARY"], cmd, str(source)],
            capture_output=True,
            check=False,
            timeout=30,
        )
        if result.returncode != 1 or b"unterminated block comment" not in result.stderr:
            raise AssertionError(
                f"{cmd} did not diagnose the incomplete comment: {result.stderr!r}"
            )
        after = source.stat()
        if (
            source.read_bytes() != text.encode()
            or not os.path.samestat(before, after)
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            raise AssertionError(f"{cmd} replaced invalid source")

    doc = {"uri": source.resolve().as_uri()}
    end = {"line": 1, "character": len(text.splitlines()[1])}
    requests = [
        message("initialize", 1),
        message(
            "textDocument/didOpen",
            textDocument={**doc, "text": text, "version": 1, "languageId": "nebula"},
        ),
        message("textDocument/semanticTokens/full", 2, textDocument=doc),
        message(
            "textDocument/didChange",
            textDocument={**doc, "version": 2},
            contentChanges=[{"range": {"start": end, "end": end}, "text": " */"}],
        ),
        message("textDocument/semanticTokens/full", 3, textDocument=doc),
        message("shutdown", 4),
        message("exit"),
    ]
    result = subprocess.run(
        [os.environ["NEBULA_BINARY"], "lsp"],
        input=b"".join(map(frame, requests)),
        capture_output=True,
        check=True,
        timeout=30,
    )
    replies = responses(result.stdout)
    if result.stderr or [r.get("id") for r in replies] != [1, None, 2, None, 3, 4]:
        raise AssertionError("invalid LSP session or response order")
    for notice in (replies[1], replies[3]):
        if (
            notice["method"] != "textDocument/publishDiagnostics"
            or notice["params"]["uri"] != doc["uri"]
        ):
            raise AssertionError(f"unexpected diagnostic notification: {notice!r}")
    (diagnostic,) = replies[1]["params"]["diagnostics"]
    if (
        diagnostic["code"] != "NBL-PAR900"
        or "unterminated block comment" not in diagnostic["message"]
        or diagnostic["range"]["start"] != {"line": 1, "character": 0}
    ):
        raise AssertionError(f"incorrect diagnostic location: {diagnostic!r}")
    if (
        replies[2]["error"]["code"] != -32803
        or "unterminated block comment" not in replies[2]["error"]["message"]
    ):
        raise AssertionError("semantic request did not report the incomplete comment")
    if (
        replies[3]["params"]["diagnostics"]
        or not replies[4]["result"]["data"]
        or replies[5]["result"] is not None
    ):
        raise AssertionError("the editor failed to recover after the closing delimiter")


if __name__ == "__main__":
    path = Path("work/comment-test.nb")
    check_layout(path)
    check_incomplete(path)
    print("comment-roundtrip-ok")
