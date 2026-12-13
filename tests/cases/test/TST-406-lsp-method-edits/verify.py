"""Apply typed workspace edits, checking exact UTF-16 ranges and resulting programs."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

FULL = "Measuring_Point_label_len"
MEMBER = "label_len"
RENAMED = "Measuring_Point_size"
DEFS = """module defs
struct Measuring_Point {
  value: Int
}
fn Measuring_Point_label_len(self: Measuring_Point) -> Int {
  return self.value
}
fn Measuring_Point_occupied(self: Measuring_Point) -> Int {
  return self.value
}
"""
MAIN = """module main
import defs
struct Other {
  value: Int
}
fn Other_label_len(self: Other) -> Int {
  return self.value
}
fn main() -> Int {
  let p = Measuring_Point(7)
  let a = /*🪐*/ p.label_len()
  let b = Measuring_Point_label_len(p)
  let c = Measuring_Point(4).label_len()
  // p.label_len() stays in the comment
  return a + b + c + Other(3).label_len()
}
"""
STATE = """module state
enum Status {
  Ready(Int)
  Stopped(Void)
}
fn prepare() -> Status {
  return Ready(17)
}
fn run() -> Int {
  match prepare() {
    Ready(n) => { return n }
    Stopped => { return 0 }
  }
}
fn Stopped() -> Int {
  return 7
}
fn consumer() -> Int {
  let used = Stopped
  return used() + Stopped()
}
"""
FILES = {"defs": DEFS, "main": MAIN, "state": STATE}


def file(name: str) -> Path:
    return Path("work", name + ".nb").resolve()


def location(name: str, line: int, word: str) -> dict:
    text = FILES[name].splitlines()[line]
    prefix = text[: text.index(word)]
    start = len(prefix.encode("utf-16-le")) // 2
    return {
        "uri": file(name).as_uri(),
        "range": {
            "start": {"line": line, "character": start},
            "end": {"line": line, "character": start + len(word)},
        },
    }


def apply(source: str, edits: list[dict]) -> str:
    lines = source.splitlines(keepends=True)
    for edit in sorted(edits, key=position_key, reverse=True):
        a = edit["range"]["start"]
        b = edit["range"]["end"]
        if a["line"] != b["line"]:
            raise AssertionError("unexpected multiline edit")
        row = a["line"]
        old = lines[row].encode("utf-16-le")
        updated = (
            old[: 2 * a["character"]]
            + edit["newText"].encode("utf-16-le")
            + old[2 * b["character"] :]
        )
        lines[row] = updated.decode("utf-16-le")
    return "".join(lines)


def position_key(item: dict) -> tuple[str, int, int]:
    start = item["range"]["start"]
    return item.get("uri", ""), start["line"], start["character"]


def check_edits(
    binary: str, result: dict, expected: list[tuple[dict, str]], entry: str
) -> None:
    changes = result["changes"]
    targets: dict[str, list[dict]] = {}
    for loc, replacement in expected:
        targets.setdefault(loc["uri"], []).append(
            {"range": loc["range"], "newText": replacement}
        )
    if {
        uri: sorted(edits, key=position_key) for uri, edits in changes.items()
    } != targets:
        raise AssertionError(f"wrong edit locations or replacements: {changes!r}")
    for name, text in FILES.items():
        source = file(name)
        source.write_text(
            apply(text, changes.get(source.as_uri(), [])), encoding="utf-8"
        )
    subprocess.run(
        [binary, "check", file(entry), "--profile", "deep"], check=True, timeout=30
    )


def main() -> None:
    binary = os.environ["NEBULA_BINARY"]
    packets = [message("initialize", 0)]
    for name, text in FILES.items():
        path = file(name)
        path.write_text(text, encoding="utf-8")
        packets.append(
            message(
                "textDocument/didOpen",
                textDocument={
                    "uri": path.as_uri(),
                    "text": text,
                    "version": 1,
                    "languageId": "nebula",
                },
            )
        )

    def request(method: str, number: int, loc: dict, **params: object) -> None:
        packets.append(
            message(
                "textDocument/" + method,
                number,
                textDocument={"uri": loc["uri"]},
                position=loc["range"]["start"],
                **params,
            )
        )

    declaration = location("defs", 4, FULL)
    origin = location("main", 10, MEMBER)
    methods = [
        (declaration, RENAMED),
        (origin, "size"),
        (location("main", 11, FULL), RENAMED),
        (location("main", 12, MEMBER), "size"),
    ]
    variant = location("state", 10, "Ready")
    variants = [(location("state", line, "Ready"), "Complete") for line in (2, 6, 10)]
    request("references", 1, origin, context={"includeDeclaration": True})
    request("references", 2, declaration, context={"includeDeclaration": False})
    request("references", 3, variant, context={"includeDeclaration": True})
    request(
        "references",
        4,
        location("main", 8, "main"),
        context={"includeDeclaration": True},
    )
    request(
        "references",
        5,
        location("main", 10, "p."),
        context={"includeDeclaration": False},
    )
    request("definition", 6, variant)
    for number, (cursor, new_name) in enumerate(
        (
            (origin, "size"),
            (declaration, RENAMED),
            (variant, "Complete"),
            (declaration, "unrelated"),
            (origin, "occupied"),
            (origin, "fn"),
            (declaration, "Measuring_Point_fn"),
            (variant, "Stopped"),
            (location("main", 0, "main"), "other"),
        ),
        7,
    ):
        request("rename", number, cursor, newName=new_name)
    shared = [(location("state", line, "Stopped"), "halt") for line in (14, 18, 19)]
    request("rename", 16, shared[0][0], newName="halt")
    request("rename", 17, shared[0][0], newName="used")
    packets.extend([message("shutdown", 18), message("exit")])
    proc = subprocess.run(
        [binary, "lsp"],
        input=b"".join(map(frame, packets)),
        capture_output=True,
        check=True,
        timeout=45,
    )
    received = responses(proc.stdout)
    if [i.get("id") for i in received] != [0, None, None, None, *range(1, 19)] or any(
        "error" in i for i in received
    ):
        raise AssertionError(f"unexpected LSP replies: {received!r}")
    for notification in received[1:4]:
        if (
            notification.get("method") != "textDocument/publishDiagnostics"
            or notification["params"]["diagnostics"]
        ):
            raise AssertionError(f"invalid source fixture: {notification!r}")
    results = {r["id"]: r["result"] for r in received if "id" in r}
    for number, uses in enumerate((methods, methods[1:], variants), 1):
        if sorted(results[number], key=position_key) != sorted(
            (loc for loc, _ in uses), key=position_key
        ):
            raise AssertionError(f"incorrect references {number}: {results[number]!r}")
    if results[4] != [location("main", 8, "main")]:
        raise AssertionError(f"module name mistaken for function: {results[4]!r}")
    if [(item["uri"], item["range"]["start"]["line"]) for item in results[5]] != [
        (file("main").as_uri(), line) for line in (10, 11)
    ]:
        raise AssertionError(f"unexpected local references: {results[5]!r}")
    if (
        results[6]["uri"] != file("state").as_uri()
        or results[6]["range"]["start"]["line"] != 2
    ):
        raise AssertionError(
            f"variant resolved to the subject function: {results[6]!r}"
        )
    for number in (7, 8):
        check_edits(binary, results[number], methods, "main")
    check_edits(binary, results[9], variants, "state")
    for number in range(10, 16):
        if results[number] is not None:
            raise AssertionError(
                f"unsupported rename {number} returned partial edits: {results[number]!r}"
            )
    check_edits(binary, results[16], shared, "state")
    if results[17] is not None:
        raise AssertionError(f"new name captures local binding: {results[17]!r}")
    print("mapped-method-edits-ok")


if __name__ == "__main__":
    main()
