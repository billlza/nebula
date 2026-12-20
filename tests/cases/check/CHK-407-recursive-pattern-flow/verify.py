"""Inspect failure edges and payload dominance in a two-field decision."""

import os
import re
import subprocess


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
            "fixtures/recursive_patterns.nb",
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
    function = proc.stdout.split("cfg_ir: fn combine entry=")[1].split("cfg_ir: fn ")[0]
    parts = re.split(r"\n  (bb\d+) preds=", function)
    blocks = dict(zip(parts[1::2], parts[2::2], strict=True))
    entry = blocks[parts[0]]
    left = re.search(r"(%\d+) : .* = load_field %\d+\.left", entry)
    right = re.search(r"(%\d+) : .* = load_field %\d+\.right", entry)
    if not left or not right or f"enum_is_variant {left[1]} " not in entry or "enum_payload" in entry:
        raise AssertionError(entry)
    left_ok, fallback = branch(entry)
    left_body = blocks[left_ok]
    if f"enum_payload {left[1]} " not in left_body or ".ok" not in left_body:
        raise AssertionError(left_body)
    check_right, rejected = branch(left_body)
    right_test = blocks[check_right]
    if rejected != fallback or f"enum_is_variant {right[1]} " not in right_test:
        raise AssertionError(function)
    if any(f"enum_payload {right[1]} " in block for block in (left_body, right_test)):
        raise AssertionError(function)
    guard, rejected = branch(right_test)
    if rejected != fallback or f"enum_payload {right[1]} " not in blocks[guard]:
        raise AssertionError(function)
    selected, rejected = branch(blocks[guard])
    if rejected != fallback or "call accept(" not in blocks[guard] or "binop" not in blocks[selected]:
        raise AssertionError(function)
    if function.count("call accept(") != 1 or ".right" not in blocks[fallback]:
        raise AssertionError(function)
    print("recursive-flow-ok")


if __name__ == "__main__":
    main()
