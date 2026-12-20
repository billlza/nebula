"""Check guarded control flow using the compiler's diagnostic IR."""

import os
import re
import subprocess
from pathlib import Path


def branch(block: str) -> tuple[str, str]:
    edge = re.search(r"term: br %\d+ \? (bb\d+) : (bb\d+)", block)
    if not edge:
        raise AssertionError(block)
    return edge[1], edge[2]


def main() -> None:
    proc = subprocess.run(
        [
            os.environ["NEBULA_BINARY"],
            "check",
            str(Path("fixtures", "match_guard_flow.nb")),
            "--profile",
            "deep",
            "--warnings-as-errors",
            "--dump-cfg-ir",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=True,
        timeout=30,
    )
    choose, statement = proc.stdout.split("cfg_ir: fn choose entry=")[1].split("cfg_ir: fn statement")
    parts = re.split(r"\n  (bb\d+) preds=", choose)
    blocks = dict(zip(parts[1::2], parts[2::2], strict=True))
    entry = blocks[parts[0]]
    if "enum_is_variant" not in entry or "call check(" in entry or "enum_payload" in entry:
        raise AssertionError(choose)
    matched, fallback = branch(entry)
    test = blocks[matched]
    selected, rejected = branch(test)
    payload = re.search(r"(%\d+) : Int = enum_payload", test)
    if not payload or f"call check({payload[1]})" not in test:
        raise AssertionError(choose)
    if rejected != fallback or "call check(" not in blocks[fallback]:
        raise AssertionError(choose)
    if f"call keep({payload[1]})" not in blocks[selected]:
        raise AssertionError(choose)
    if choose.count("call check(") != 2 or choose.count("call keep(") != 1:
        raise AssertionError(choose)
    if statement.count("call check(") != 3 or statement.count("call keep(") != 4:
        raise AssertionError(statement)
    print("match-guard-flow-ok")


if __name__ == "__main__":
    main()
