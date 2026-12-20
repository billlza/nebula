"""Exercise nested match navigation against the running language server."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

SOURCE = """struct Pair { id: Int }
enum Other { Found(Int) }
enum Inner {
  Found(Pair)
  Missing(Void)
}
enum Box<T> { Wrap(T) }
fn expression(v: Box<Inner>) -> Int {
  return match v {
    Wrap(Found({ id: value })) => value,
    Wrap(Missing()) => 0,
  }
}
fn statement(v: Box<Inner>) -> Int {
  match v {
    Wrap(Found(value)) => { return value.id }
    Wrap(Missing()) => { return 0 }
  }
}
"""


def position(line: int, word: str, *, last: bool = False) -> dict:
    row = SOURCE.splitlines()[line]
    return {"line": line, "character": row.rindex(word) if last else row.index(word)}


def main() -> None:
    source = Path("work", "patterns.nb").resolve()
    source.write_text(SOURCE, encoding="utf-8")
    document = {"uri": source.as_uri()}
    packets = [
        message("initialize", 0),
        message(
            "textDocument/didOpen",
            textDocument={**document, "text": SOURCE, "version": 1, "languageId": "nebula"},
        ),
    ]
    expected = []
    for line in (9, 15):
        for word, declaration in (("Found", 3), ("value", line)):
            expected.append(position(declaration, word))
            packets.append(
                message(
                    "textDocument/definition",
                    len(expected),
                    textDocument=document,
                    position=position(line, word, last=True),
                )
            )
    packets.extend([
        message(
            "textDocument/rename",
            5,
            textDocument=document,
            position=position(9, "Found"),
            newName="Present",
        ),
        message("shutdown", 6),
        message("exit"),
    ])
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
    for number, target in enumerate(expected, 1):
        found = results[number]
        if found["uri"] != source.as_uri() or found["range"]["start"] != target:
            raise AssertionError(f"definition {number}: expected {target}, got {found}")
    edits = results[5]["changes"][source.as_uri()]
    if sorted(edit["range"]["start"]["line"] for edit in edits) != [3, 9, 15]:
        raise AssertionError(f"rename reached the wrong variant: {edits}")
    print("nested-navigation-ok")


if __name__ == "__main__":
    main()
