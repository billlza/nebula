"""Resolve match binders, even when guards and sibling arms use the same spelling."""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

SOURCE = """struct Pair { id: Int }
enum Entry { Found(Pair) Missing(Void) }
enum Box<T> { Wrap(T) }
fn positive(n: Int) -> Bool { return n > 0 }
fn expression(v: Box<Entry>, value: Int) -> Int {
  return match v {
    Wrap(Found({ id: value })) if positive(value) => value,
    Wrap(Found({ id: value })) => value + 1,
    _ => value,
  }
}
fn statement(v: Entry, value: Int) -> Int {
  match v {
    Found({ id: value }) if positive(value) => { return value }
    _ => { return value }
  }
}
"""


def positions(line: int) -> list[dict]:
    return [
        {"line": line, "character": m.start()}
        for m in re.finditer(r"\bvalue\b", SOURCE.splitlines()[line])
    ]


def main() -> None:
    source = Path("work", "guards.nb").resolve()
    source.write_text(SOURCE, encoding="utf-8")
    document = {"uri": source.as_uri()}
    packets = [
        message("initialize", 0),
        message(
            "textDocument/didOpen",
            textDocument={**document, "text": SOURCE, "version": 1, "languageId": "nebula"},
        ),
    ]
    for line in (6, 13):
        guard = positions(line)[1]
        packets.append(message("textDocument/definition", line, textDocument=document, position=guard))
        packets.append(
            message(
                "textDocument/references",
                line + 20,
                textDocument=document,
                position=guard,
                context={"includeDeclaration": True},
            )
        )
    packets.append(
        message(
            "textDocument/rename",
            39,
            textDocument=document,
            position={"line": 6, "character": SOURCE.splitlines()[6].index("positive")},
            newName="accepted",
        )
    )
    packets.extend([message("shutdown", 40), message("exit")])
    proc = subprocess.run(
        [os.environ["NEBULA_BINARY"], "lsp"],
        input=b"".join(map(frame, packets)),
        capture_output=True,
        check=True,
        timeout=30,
    )
    replies = responses(proc.stdout)
    if replies[1]["params"]["diagnostics"]:
        raise AssertionError(replies[1])
    results = {reply["id"]: reply["result"] for reply in replies if "id" in reply}
    for line in (6, 13):
        definition = results[line]
        if definition["uri"] != source.as_uri() or definition["range"]["start"] != positions(line)[0]:
            raise AssertionError(definition)
        refs = results[line + 20]
        actual = sorted((ref["range"]["start"] for ref in refs), key=lambda p: p["character"])
        if actual != positions(line):
            raise AssertionError((refs, positions(line)))
    edits = results[39]["changes"][source.as_uri()]
    if any(edit["newText"] != "accepted" for edit in edits):
        raise AssertionError(edits)
    if sorted(edit["range"]["start"]["line"] for edit in edits) != [3, 6, 13]:
        raise AssertionError(edits)
    print("match-guard-navigation-ok")


if __name__ == "__main__":
    main()
