"""Exercise document symbols through a real stdio session, including changes."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

FUNCTION = 'fn main() -> Void {\r\n  print("星云🚀")\r\n}'
ASYNC = "@test\r\nasync fn /* 🪐 launch */ launch() -> Int { return 4 }"
STRUCT = "struct /*Box*/ Box<T> { value: T }"
FOREIGN = "extern fn /* external */ external(x: Int) -> Int"
ENUM = "enum State { None(Void), Ready(/* 🚀 */ Int) }"
UI = "ui Screen() {}"
DECLARATIONS = (
    ("main", FUNCTION), ("launch", ASYNC), ("Box", STRUCT),
    ("external", FOREIGN), ("State", ENUM), ("Screen", UI),
)
SOURCE = "module demo\r\n" + "\r\n".join(decl for _, decl in DECLARATIONS) + "\r\n"


def excerpt(text: str, region: dict) -> str:
    encoded = text.encode("utf-16-le")
    lines = text.split("\n")

    def offset(pos: dict) -> int:
        line, column = pos["line"], pos["character"]
        if not 0 <= line < len(lines):
            raise AssertionError(f"line out of bounds: {pos}")
        length = len(lines[line].removesuffix("\r").encode("utf-16-le")) // 2
        if not 0 <= column <= length:
            raise AssertionError(f"character out of bounds: {pos}")
        prefix = "".join(row + "\n" for row in lines[:line])
        return len(prefix.encode("utf-16-le")) + 2 * column

    return encoded[offset(region["start"]):offset(region["end"])].decode("utf-16-le")


def check(text: str, item: dict, name: str, expected: str, parent: dict | None = None) -> None:
    extent, selection = item["range"], item["selectionRange"]

    def point(pos: dict) -> tuple[int, int]:
        return pos["line"], pos["character"]

    for outer, inner in ((extent, selection), (parent or extent, extent)):
        if not (
            point(outer["start"]) <= point(inner["start"])
            < point(inner["end"]) <= point(outer["end"])
        ):
            raise AssertionError(f"invalid document range for {name}: {outer}, {inner}")
    if item["name"] != name or excerpt(text, selection) != name or excerpt(text, extent) != expected:
        raise AssertionError(f"unexpected symbol for {name}: {item}")


def main() -> None:
    path = Path("work/outline.nb").resolve()
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(SOURCE.encode())
    uri = path.as_uri()
    incomplete = "/* 🪐 */ async fn interrupted("
    repaired = "/* 🪐 */ fn repaired() -> Void {}  fn second() -> Void {}"
    packet = [
        message("initialize", 1),
        message("initialized"),
        message("textDocument/didOpen", textDocument={
            "uri": uri, "languageId": "nebula", "version": 1, "text": SOURCE,
        }),
        message("textDocument/documentSymbol", 2, textDocument={"uri": uri}),
    ]
    for index, source in enumerate((incomplete, repaired), 3):
        packet.extend((
            message("textDocument/didChange", textDocument={"uri": uri, "version": index - 1},
                    contentChanges=[{"text": source}]),
            message("textDocument/documentSymbol", index, textDocument={"uri": uri}),
        ))
    packet.extend((message("shutdown", 5), message("exit")))
    process = subprocess.run(
        [os.environ["NEBULA_BINARY"], "lsp"],
        input=b"".join(frame(entry) for entry in packet),
        capture_output=True,
        timeout=45,
        check=True,
    )
    replies = [r for r in responses(process.stdout) if "id" in r]
    if [r["id"] for r in replies] != [1, 2, 3, 4, 5] or any("error" in r for r in replies):
        raise AssertionError(f"invalid document symbol responses: {replies!r}")
    symbols = replies[1]["result"]
    for item, (name, decl) in zip(symbols, DECLARATIONS, strict=True):
        check(SOURCE, item, name, decl)
    enum = symbols[4]
    empty, ready = enum["children"]
    check(SOURCE, empty, "None", "None(Void)", enum["range"])
    check(SOURCE, ready, "Ready", "Ready(/* 🚀 */ Int)", enum["range"])
    partial, = replies[2]["result"]
    check(incomplete, partial, "interrupted", "async fn interrupted")
    first, second = replies[3]["result"]
    check(repaired, first, "repaired", "fn repaired() -> Void {}")
    check(repaired, second, "second", "fn second() -> Void {}")
    if path.read_bytes() != SOURCE.encode():
        raise AssertionError("a document-symbol request changed the file")
    print("document-symbol-ranges-ok")


if __name__ == "__main__":
    main()
