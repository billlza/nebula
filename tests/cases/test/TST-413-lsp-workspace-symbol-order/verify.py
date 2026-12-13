"""Search open documents in a different order from the expected results."""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

FIRST = "fn demo_fn() -> Void {}"
SECOND = "fn demo_fn() -> Int { let demo_local = 1 return demo_local }"
STATE = "enum DemoState { DemoY(Void), DemoX(Int) }"
DRAFT = "async fn demo_unfinished"
DISK = b"module stale\nfn demo_stale() -> Void {}\n"


def main() -> None:
    documents = {
        "beta": ("preview_b", SECOND),
        "alpha": ("preview_a", f"/* 🪐 */ {FIRST} /* 🪐 */ {STATE}"),
        "draft": ("preview_c", f"/* 🚲 */ {DRAFT}("),
    }
    files = {}
    packet = [message("initialize", 1), message("initialized")]
    for folder, (module, line) in documents.items():
        path = Path("work", folder, "entry.nb").resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(DISK)
        files[folder] = path
        packet.append(message("textDocument/didOpen", textDocument={
            "uri": path.as_uri(), "version": 1, "languageId": "nebula",
            "text": f"module {module}\r\n{line}\r\n",
        }))

    def symbol(folder: str, name: str, kind: int, declaration: str) -> dict:
        module, line = documents[folder]
        index = line.index(declaration)

        def point(column: int) -> dict:
            return {"line": 1, "character": len(line[:column].encode("utf-16-le")) // 2}

        return {
            "name": name,
            "kind": kind,
            "containerName": f"entry::{module}",
            "location": {
                "uri": files[folder].as_uri(),
                "range": {"start": point(index), "end": point(index + len(declaration))},
            },
        }

    first = symbol("alpha", "demo_fn", 12, FIRST)
    second = symbol("beta", "demo_fn", 12, SECOND)
    draft = symbol("draft", "demo_unfinished", 12, DRAFT)
    enum = symbol("alpha", "DemoState", 10, STATE)
    x = symbol("alpha", "DemoX", 22, "DemoX(Int)")
    y = symbol("alpha", "DemoY", 22, "DemoY(Void)")
    searches = {
        "DeMo": [enum, x, y, first, second, draft],
        "::pReView_a": [enum, x, y, first],
        "fn DeMo_fn": [first, second],
        "DemoX": [x],
        "demo_local": [],
        "demo_stale": [],
    }
    for request_id, query in enumerate(searches, 2):
        packet.append(message("workspace/symbol", request_id, query=query))
    shutdown = len(searches) + 2
    packet.extend((message("shutdown", shutdown), message("exit")))
    proc = subprocess.run(
        [os.environ["NEBULA_BINARY"], "lsp"],
        input=b"".join(frame(entry) for entry in packet),
        capture_output=True,
        check=True,
        timeout=45,
    )
    replies = [r for r in responses(proc.stdout) if "id" in r]
    if [r["id"] for r in replies] != list(range(1, shutdown + 1)):
        raise AssertionError("missing or reordered workspace replies")
    for query, reply in zip(searches, replies[1:-1], strict=True):
        if reply.get("result") != searches[query] or "error" in reply:
            raise AssertionError(f"incorrect results for {query!r}: {reply!r}")
    if any(path.read_bytes() != DISK for path in files.values()):
        raise AssertionError("workspace search changed the disk files")
    print("workspace-symbols-ok")


if __name__ == "__main__":
    main()
