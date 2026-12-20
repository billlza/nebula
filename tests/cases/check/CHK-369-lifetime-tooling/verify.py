"""Check lifetime-bearing signatures from the same syntax tree in fmt and LSP."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

SOURCE = """struct Slot<'a,T>{ref 'a item:T}
struct Split<'a,'b,T>{ref shared 'a first:T second:Slot<'b,T>}
fn read<'a,'b>(ref shared p:Split<'a,'b,Int>)->ref shared 'a Int {
  let ref shared value=p.first
  return value
}
fn choose<'a,'b,T>(ref 'a x:T,ref 'b y:T)->Slot<'b,T> where 'a:'b {
  // Shorten the caller's first loan.
  return Slot(x)
}
async fn store<'a>(ref 'a n:Int,step:Int)-> Int{
  let f=async fn[ref n,ref shared step]()->Int{n=n+step return n}
  return await f()
}
"""
EXPECTED = [
    "struct Slot<'a, T>",
    "struct Split<'a, 'b, T>",
    "fn read<'a, 'b>(ref shared p: Split<'a, 'b, Int>) -> ref shared 'a Int",
    "fn choose<'a, 'b, T>(ref 'a x: T, ref 'b y: T) -> Slot<'b, T> where 'a: 'b",
    "async fn store<'a>(ref 'a n: Int, step: Int) -> Int",
]


def main() -> None:
    binary = os.environ["NEBULA_BINARY"]
    path = Path("work/lending.nb").resolve()
    path.write_text(SOURCE, encoding="utf-8")
    command = [binary, "fmt", path]
    subprocess.run(command, check=True, timeout=30)
    text = path.read_text(encoding="utf-8")
    subprocess.run(command, check=True, timeout=30)
    if path.read_text(encoding="utf-8") != text:
        raise AssertionError("formatter changed its own output")
    for marker in [
        *EXPECTED,
        "ref 'a item: T",
        "ref shared 'a first: T",
        "async fn[ref n, ref shared step]() -> Int",
        "second: Slot<'b, T>",
        "let ref shared value = p.first",
        "// Shorten the caller's first loan.",
    ]:
        if text.count(marker) != 1:
            raise AssertionError((marker, text))
    subprocess.run([binary, "check", path], check=True, timeout=30)
    document = {"uri": path.as_uri()}
    packet = [
        message("initialize", 1),
        message("initialized"),
        message(
            "textDocument/didOpen",
            textDocument={
                **document,
                "version": 1,
                "languageId": "nebula",
                "text": text,
            },
        ),
        message("textDocument/documentSymbol", 2, textDocument=document),
        message("shutdown", 3),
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
    details = [symbol["detail"] for symbol in replies[2]]
    if details != EXPECTED:
        raise AssertionError(details)
    print("lifetime-tooling-ok")


if __name__ == "__main__":
    main()
