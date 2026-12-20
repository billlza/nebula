"""Exercise recursive patterns through formatter and language server entry points."""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

SOURCE = """struct Data { amount: Int }
enum Other { Taken(Int) }
enum Choice { Taken(Data) Missing(Void) }
struct Envelope { choice: Choice nested: Data }

fn expression(v: Envelope) -> Int {
  let {nested:{amount:outer}} = v
  return match v {
    {choice:Taken({amount:hit})} if hit > outer => hit,
    {choice:Taken({amount:hit})} => hit + outer,
    {choice:Missing()} => outer,
  }
}

fn statement(v: Envelope) -> Int {
  match v {
    { choice: Taken({ amount: hit }) } if hit > 0 => { return hit }
    _ => { return 0 }
  }
}
"""
BINARY = os.environ["NEBULA_BINARY"]


def positions(line: int, name: str) -> list[dict]:
    return [
        {"line": line, "character": match.start()}
        for match in re.finditer(rf"\b{name}\b", SOURCE.splitlines()[line])
    ]


def request(text: str, queries: list[tuple[str, dict]]) -> list[dict]:
    source = Path("work", "recursive.nb").resolve()
    source.write_text(text, encoding="utf-8")
    doc = {"uri": source.as_uri()}
    packets = [
        message("initialize", 0),
        message(
            "textDocument/didOpen",
            textDocument={**doc, "text": text, "version": 1, "languageId": "nebula"},
        ),
    ]
    for number, (method, args) in enumerate(queries, start=1):
        packets.append(message("textDocument/" + method, number, textDocument=doc, **args))
    packets.extend([message("shutdown", len(queries) + 1), message("exit")])
    process = subprocess.run(
        [BINARY, "lsp"],
        input=b"".join(map(frame, packets)),
        capture_output=True,
        check=True,
        timeout=30,
    )
    replies = responses(process.stdout)
    diagnostics = replies[1]["params"]["diagnostics"]
    if text == SOURCE and diagnostics:
        raise AssertionError(diagnostics)
    if text != SOURCE and not any(d["code"] == "NBL-PAR900" for d in diagnostics):
        raise AssertionError(diagnostics)
    return [reply["result"] for reply in replies[2:-1]]


def navigation() -> None:
    queries = []
    targets = []
    for line, word, declaration in (
        (8, "outer", 6),
        (8, "Taken", 2),
        (8, "hit", 8),
        (9, "hit", 9),
        (16, "hit", 16),
    ):
        targets.append(positions(declaration, word)[0])
        queries.append(("definition", {"position": positions(line, word)[-1]}))
    for line in (8, 16):
        queries.append((
            "references",
            {"position": positions(line, "hit")[1], "context": {"includeDeclaration": True}},
        ))
    queries.append(("rename", {"position": positions(8, "Taken")[0], "newName": "Found"}))
    results = request(SOURCE, queries)
    if [item["range"]["start"] for item in results[:5]] != targets:
        raise AssertionError((results, targets))
    for refs, line in zip(results[5:7], (8, 16), strict=True):
        found = sorted((ref["range"]["start"] for ref in refs), key=lambda p: p["character"])
        if found != positions(line, "hit"):
            raise AssertionError(refs)
    edits = results[-1]["changes"][Path("work", "recursive.nb").resolve().as_uri()]
    if sorted(edit["range"]["start"]["line"] for edit in edits) != [2, 8, 9, 16]:
        raise AssertionError(edits)


def recovery() -> None:
    # An unfinished function still offers bindings from complete patterns.
    results = request(SOURCE.rstrip()[:-1], [
        ("completion", {"position": positions(i, "hit")[-1]}) for i in (8, 16)
    ])
    for result, expected in zip(results, ({"outer", "hit"}, {"hit"}), strict=True):
        locals_ = {
            item["label"]
            for item in result
            if item.get("detail", "").startswith(("match ", "let "))
        }
        if locals_ != expected:
            raise AssertionError((locals_, expected))


def formatting() -> None:
    source = Path("work", "roundtrip.nb")
    source.write_text(SOURCE, encoding="utf-8")
    command = [BINARY, "fmt", str(source)]
    subprocess.run(command, check=True, timeout=30)
    first = source.read_text(encoding="utf-8")
    for part in ("{ nested: { amount: outer } }", "{ choice: Taken({ amount: hit }) }", "Missing()"):
        if part not in first:
            raise AssertionError(first)
    subprocess.run(command, check=True, timeout=30)
    if source.read_text(encoding="utf-8") != first:
        raise AssertionError("formatting was not idempotent")
    subprocess.run([BINARY, "check", str(source), "--warnings-as-errors"], check=True, timeout=30)


if __name__ == "__main__":
    formatting()
    navigation()
    recovery()
    print("recursive-tooling-ok")
