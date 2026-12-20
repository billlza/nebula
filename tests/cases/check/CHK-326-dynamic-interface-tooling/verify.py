"""Run the formatter and the language server over an explicitly packed receiver."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

SOURCE = """interface Read<T> {
  // required operation
  fn get(item:T)->Int
}
impl Read<Int> {fn get(input:Int)->Int {return input}}
fn consume(value:dyn < Read >)->Int {return value.get()}
fn main()->Int {return consume(dyn < Read >.from(42))}
"""


def main() -> None:
    binary = os.environ["NEBULA_BINARY"]
    path = Path("work/dynamic.nb").resolve()
    path.write_text(SOURCE, encoding="utf-8")
    command = [binary, "fmt", str(path)]
    subprocess.run(command, check=True, timeout=30)
    first = path.read_text(encoding="utf-8")
    for marker in ("// required operation", "value: dyn<Read>", "dyn<Read>.from(42)", "value.get()"):
        if first.count(marker) != 1:
            raise AssertionError((marker, first))
    subprocess.run(command, check=True, timeout=30)
    if first != path.read_text(encoding="utf-8"):
        raise AssertionError("formatter changed its own output")
    subprocess.run([binary, "check", str(path)], check=True, timeout=30)
    index = first.index(".get()") + 1
    position = {
        "line": first.count("\n", 0, index),
        "character": index - first.rfind("\n", 0, index) - 1,
    }
    document = {"uri": path.as_uri()}
    packet = [
        message("initialize", 1),
        message("initialized"),
        message(
            "textDocument/didOpen",
            textDocument={**document, "version": 1, "languageId": "nebula", "text": first},
        ),
        message("textDocument/documentSymbol", 2, textDocument=document),
        message("textDocument/definition", 3, textDocument=document, position=position),
        message("textDocument/hover", 4, textDocument=document, position=position),
        message("shutdown", 5),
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
    symbols = {symbol["detail"]: symbol for symbol in replies[2]}
    target = symbols["interface Read<T>"]["children"][0]
    if replies[3]["range"] != target["range"] or target["name"] != "get":
        raise AssertionError(replies[3])
    if "interface Read<T>" not in replies[4]["contents"]["value"]:
        raise AssertionError(replies[4])
    print("dynamic-tooling-ok")


if __name__ == "__main__":
    main()
