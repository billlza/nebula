"""Check syntax preservation and navigation through real LSP stdio frames."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

SOURCE = """interface Eq < T > {
  // required operation
  fn eq(left:T,right:T)->Bool
}
impl Eq <Int> {
  // selected for integers
  fn eq(a:Int,b:Int)->Bool {return a==b}
}
impl Eq <Bool> {
  fn eq(a:Bool,b:Bool)->Bool {return a==b}
}
fn same<T>(a:T,b:T)->Bool where T:Eq<T> {return Eq<T>.eq(a,b)}
fn main()->Int {if same(1,2) {return 1} return 0}
"""


def position(source: str, needle: str, offset: int = 0) -> dict:
    index = source.index(needle) + offset
    return {
        "line": source.count("\n", 0, index),
        "character": index - source.rfind("\n", 0, index) - 1,
    }


def check_navigation(binary: str, path: Path, text: str, multiple: bool) -> None:
    document = {"uri": path.as_uri()}
    cursor = position(text, ".eq(a, b)", 1)
    packet = [
        message("initialize", 1),
        message("initialized"),
        message(
            "textDocument/didOpen",
            textDocument={**document, "version": 1, "languageId": "nebula", "text": text},
        ),
        message("textDocument/documentSymbol", 2, textDocument=document),
        message("textDocument/definition", 3, textDocument=document, position=cursor),
        message("textDocument/hover", 4, textDocument=document, position=cursor),
        message(
            "textDocument/definition",
            5,
            textDocument=document,
            position=position(text, "same(1, 2)"),
        ),
        message("shutdown", 6),
        message("exit"),
    ]
    proc = subprocess.run(
        [binary, "lsp"],
        input=b"".join(frame(entry) for entry in packet),
        capture_output=True,
        check=True,
        timeout=30,
    )
    replies = {r["id"]: r["result"] for r in responses(proc.stdout) if "id" in r}
    outlines = {s["detail"]: s for s in replies[2]}
    for label in ("interface Eq<T>", "impl Eq<Int>", "impl Eq<Bool>"):
        symbol = outlines[label]
        child = symbol["children"][0]
        if symbol["kind"] != 11 or child["name"] != "eq" or child["kind"] != 6:
            raise AssertionError(symbol)
    owner = "interface Eq<T>" if multiple else "impl Eq<Int>"
    if replies[3]["range"] != outlines[owner]["children"][0]["range"]:
        raise AssertionError((owner, replies[3]))
    if owner not in replies[4]["contents"]["value"]:
        raise AssertionError((owner, replies[4]))
    generic = outlines["fn same<T>(a: T, b: T) -> Bool where T: Eq<T>"]
    if replies[5]["range"] != generic["range"]:
        raise AssertionError(replies[5])


def main() -> None:
    binary = os.environ["NEBULA_BINARY"]
    path = Path("work/contract.nb").resolve()
    path.write_text(SOURCE, encoding="utf-8")
    command = [binary, "fmt", str(path)]
    subprocess.run(command, check=True, timeout=30)
    first = path.read_bytes()
    for expected in (
        b"// required operation",
        b"// selected for integers",
        b"interface Eq<T>",
        b"impl Eq<Int>",
        b"where T: Eq<T>",
        b"Eq<T>.eq(a, b)",
    ):
        if first.count(expected) != 1:
            raise AssertionError(f"lost or duplicated {expected!r}: {first!r}")
    subprocess.run(command, check=True, timeout=30)
    if path.read_bytes() != first:
        raise AssertionError("formatting is not idempotent")
    subprocess.run([binary, "check", str(path)], check=True, timeout=30)
    text = path.read_text(encoding="utf-8")
    check_navigation(binary, path, text, False)
    check_navigation(binary, path, text + "fn another() -> Bool { return same(true, false) }\n", True)
    print("interface-tooling-ok")


if __name__ == "__main__":
    main()
