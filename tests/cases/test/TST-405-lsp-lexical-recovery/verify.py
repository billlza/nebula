"""A temporarily invalid editor buffer must not take down the LSP session."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses


def main() -> None:
    path = Path("work/editor.nb").resolve()
    text = "fn main() -> Int {\n  let broken = 0b102\n  return broken\n}\n"
    path.write_text(text.replace("0b102", "0b101"), encoding="utf-8")
    doc = {"uri": path.as_uri()}
    cursor = {"line": 2, "character": 12}
    digit = text.splitlines()[1].index("2")
    change = {
        "range": {
            "start": {"line": 1, "character": digit},
            "end": {"line": 1, "character": digit + 1},
        },
        "text": "1",
    }
    requests = [
        message("initialize", 1),
        message(
            "textDocument/didOpen",
            textDocument={**doc, "version": 1, "text": text, "languageId": "nebula"},
        ),
        message("textDocument/semanticTokens/full", "tokens-α", textDocument=doc),
        message("textDocument/definition", 2, textDocument=doc, position=cursor),
        message(
            "textDocument/codeAction",
            3,
            textDocument=doc,
            range={"start": cursor, "end": cursor},
            context={"diagnostics": []},
        ),
        message(
            "textDocument/didChange",
            textDocument={**doc, "version": 2},
            contentChanges=[change],
        ),
        message("textDocument/semanticTokens/full", 4, textDocument=doc),
        message("textDocument/definition", 5, textDocument=doc, position=cursor),
        message("shutdown", 6),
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
    if result.stderr or any(item.get("jsonrpc") != "2.0" for item in replies):
        raise AssertionError(f"invalid protocol output: {result.stderr!r}")
    if [item.get("id") for item in replies] != [
        1,
        None,
        "tokens-α",
        2,
        3,
        None,
        4,
        5,
        6,
    ]:
        raise AssertionError("unexpected response IDs or notification order")
    for item in (replies[1], replies[5]):
        if (
            item.get("method") != "textDocument/publishDiagnostics"
            or item["params"]["uri"] != doc["uri"]
        ):
            raise AssertionError(f"unexpected notification: {item!r}")
    broken = replies[1]["params"]["diagnostics"]
    if not any(
        d["code"] == "NBL-PAR900" and "invalid digit" in d["message"] for d in broken
    ):
        raise AssertionError(f"missing lexical diagnostic: {broken!r}")
    for r in replies[2:4]:
        if (
            "result" in r
            or r["error"]["code"] != -32803
            or "invalid digit" not in r["error"]["message"]
        ):
            raise AssertionError(f"request did not preserve the lexical error: {r!r}")
    if not isinstance(replies[4]["result"], list):
        raise TypeError("diagnostic-based code actions must remain available")
    if replies[5]["params"]["diagnostics"] or not replies[6]["result"]["data"]:
        raise AssertionError("the incremental repair did not restore semantic analysis")
    definition = replies[7]["result"]
    if definition["uri"] != doc["uri"] or definition["range"]["start"]["line"] != 1:
        raise AssertionError(f"unexpected definition after repair: {definition!r}")
    if replies[8]["result"] is not None:
        raise AssertionError("invalid shutdown response")
    print("lsp-session-recovery-ok")


if __name__ == "__main__":
    main()
