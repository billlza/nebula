"""Keep typed bindings aligned with the active buffer and UTF-16 editor positions."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from lsp_frames import frame, message, responses

LOCAL = """fn main() -> Int {
  let sample = 9
  return sample + sample
}
"""
PEER = """fn other() -> Int {
  let sample = 2
  return sample
}
"""
METHOD = """struct Point {
  x: Int
}

fn Point_len(self: Point) -> Int {
  return self.x
}

fn helper(a: Int) -> Int {
  return a
}

fn main() -> Int {
  let point = Point(7)
  return /*🪐🪐🪐🪐*/ helper(point.len())
}
"""


def opened(path: Path, text: str) -> dict:
    return message(
        "textDocument/didOpen",
        textDocument={
            "uri": path.as_uri(),
            "version": 1,
            "languageId": "nebula",
            "text": text,
        },
    )


def exchange(requests: list[dict]) -> tuple[dict, list[dict]]:
    packet = b"".join(
        frame(m)
        for m in [
            message("initialize", 0),
            *requests,
            message("shutdown", 99),
            message("exit"),
        ]
    )
    reply = subprocess.run(
        [os.environ["NEBULA_BINARY"], "lsp"],
        input=packet,
        capture_output=True,
        check=True,
        timeout=30,
    )
    received = responses(reply.stdout)
    ids = [0] + [m["id"] for m in requests if "id" in m] + [99]
    if [m["id"] for m in received if "id" in m] != ids:
        raise AssertionError("missing, duplicate or reordered LSP responses")
    if any(m.get("jsonrpc") != "2.0" or "error" in m for m in received):
        raise AssertionError(f"LSP request failed: {received!r}")
    return (
        {m["id"]: m["result"] for m in received if "id" in m},
        [
            m["params"]
            for m in received
            if m.get("method") == "textDocument/publishDiagnostics"
        ],
    )


def local_references(active: Path, peer: Path) -> None:
    def references(number: int) -> dict:
        return message(
            "textDocument/references",
            number,
            textDocument={"uri": active.as_uri()},
            position={"line": 2, "character": 11},
            context={"includeDeclaration": True},
        )

    results, _ = exchange(
        [
            opened(active, LOCAL),
            references(1),
            opened(peer, PEER),
            references(2),
            message("textDocument/didClose", textDocument={"uri": peer.as_uri()}),
            references(3),
        ]
    )
    expected = [(1, 2), (2, 9), (2, 18)]
    for number in (1, 2, 3):
        sites = results[number]
        if any(item["uri"] != active.as_uri() for item in sites):
            raise AssertionError("an unrelated file contributed a local reference")
        positions = sorted(
            (item["range"]["start"]["line"], item["range"]["start"]["character"])
            for item in sites
        )
        if positions != expected:
            raise AssertionError(f"references {number}: {positions} != {expected}")


def unicode_requests(active: Path, text: str) -> None:
    document = {"uri": active.as_uri()}
    line = text.splitlines()[14]

    def position(s: str) -> dict:
        prefix = line[: line.index(s)]
        return {"line": 14, "character": len(prefix.encode("utf-16-le")) // 2}

    results, diagnostics = exchange(
        [
            opened(active, text),
            message(
                "textDocument/rename",
                1,
                textDocument=document,
                position=position("helper"),
                newName="updated",
            ),
            message(
                "textDocument/definition",
                2,
                textDocument=document,
                position=position("len"),
            ),
            message(
                "textDocument/signatureHelp",
                3,
                textDocument=document,
                position=position("))"),
            ),
            message(
                "textDocument/hover", 4, textDocument=document, position=position("len")
            ),
            message("textDocument/semanticTokens/full", 5, textDocument=document),
        ]
    )
    if diagnostics != [{"uri": active.as_uri(), "diagnostics": []}]:
        raise AssertionError(f"unexpected method diagnostics: {diagnostics!r}")
    if not results[1] or set(results[1]["changes"]) != {active.as_uri()}:
        raise AssertionError(f"wrong rename target: {results[1]!r}")
    edits = results[1]["changes"][active.as_uri()]
    locations = sorted(
        (
            e["range"]["start"]["line"],
            e["range"]["start"]["character"],
            e["range"]["end"]["line"],
            e["range"]["end"]["character"],
            e["newText"],
        )
        for e in edits
    )
    if locations != [(8, 3, 8, 9, "updated"), (14, 22, 14, 28, "updated")]:
        raise AssertionError(f"unexpected UTF-16 edits: {locations!r}")
    if results[2]["uri"] != active.as_uri() or results[2]["range"]["start"] != {
        "line": 4,
        "character": 0,
    }:
        raise AssertionError(f"wrong definition: {results[2]!r}")
    label = "fn Point_len(self: Point) -> Int"
    if (
        results[3]["signatures"][0]["label"] != label
        or results[4]["contents"]["value"] != label
    ):
        raise AssertionError("method hover and signature disagree")
    types = results[0]["capabilities"]["semanticTokensProvider"]["legend"]["tokenTypes"]
    encoded = results[5]["data"]
    row = col = 0
    tokens = []
    for i in range(0, len(encoded), 5):
        delta, offset, length, kind, _ = encoded[i : i + 5]
        row += delta
        col = offset if delta else col + offset
        if row == 14:
            tokens.append((col, length, types[kind]))
    if (35, 3, "method") not in tokens or (22, 6, "function") not in tokens:
        raise AssertionError(f"wrong semantic classifications: {tokens!r}")


def import_overlays(root: Path) -> None:
    active = root / "entry.nb"
    saved = root / "saved.nb"
    edited = root / "edited.nb"
    body = "fn main() -> Int { return calculate() }\n"
    original = "module entry\nimport saved\n" + body
    live = original.replace("import saved", "import edited")
    saved_text = "module saved\n\nfn calculate() -> Int { return 1 }\n"
    edited_text = "module edited\nfn calculate() -> Int { return 2 }\n"
    for file, text in ((active, original), (saved, saved_text), (edited, edited_text)):
        file.write_bytes(text.encode())

    def definition(number: int) -> dict:
        return message(
            "textDocument/definition",
            number,
            textDocument={"uri": active.as_uri()},
            position={"line": 2, "character": body.index("calculate") + 1},
        )

    def change(version: int, text: str) -> dict:
        return message(
            "textDocument/didChange",
            textDocument={"uri": active.as_uri(), "version": version},
            contentChanges=[{"text": text}],
        )

    results, notices = exchange(
        [
            opened(edited, edited_text.replace("fn calculate", "\n\nfn calculate")),
            opened(active, live),
            definition(11),
            message("textDocument/didClose", textDocument={"uri": edited.as_uri()}),
            definition(12),
            change(2, live.replace("import edited", "import absent")),
            definition(13),
            change(3, original),
            definition(14),
        ]
    )
    for number, target, line in ((11, edited, 3), (12, edited, 1), (14, saved, 2)):
        location = results[number]
        if (
            not location
            or location["uri"] != target.as_uri()
            or location["range"]["start"]["line"] != line
        ):
            raise AssertionError(f"stale import for request {number}: {location!r}")
    diagnostics = [n["diagnostics"] for n in notices if n["uri"] == active.as_uri()]
    if len(diagnostics) != 3 or diagnostics[0] or diagnostics[2]:
        raise AssertionError(
            f"diagnostics did not follow active imports: {diagnostics!r}"
        )
    if results[13] is not None or not any(
        d["code"] == "NBL-CLI-MOD-NOTFOUND" for d in diagnostics[1]
    ):
        raise AssertionError("missing import resolved from a stale graph")
    if (
        active.read_bytes() != original.encode()
        or edited.read_bytes() != edited_text.encode()
    ):
        raise AssertionError("unsaved editor changes leaked to disk")


def main() -> None:
    root = Path("work").resolve()
    peer = root / "a previous.nb"
    active = root / "z active.nb"
    peer.write_text(PEER, encoding="utf-8")
    active.write_text("fn main() -> Int {\n  return 1\n}\n", encoding="utf-8")
    import_overlays(root)
    local_references(active, peer)
    unicode_requests(active, METHOD.replace("🪐🪐🪐🪐", "abcdefgh"))
    unicode_requests(active, METHOD)
    print("lsp-document-snapshot-ok")


if __name__ == "__main__":
    main()
