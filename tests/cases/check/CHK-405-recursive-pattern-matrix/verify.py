"""Compare the compiler's diagnostics against a concrete finite truth table."""

import itertools
import json
import os
import random
import subprocess
from pathlib import Path


def check(source: str, expected: list[tuple[int, str]], message: str = "") -> None:
    program = Path("work", "patterns.nb")
    program.write_text(source, encoding="utf-8")
    proc = subprocess.run(
        [os.environ["NEBULA_BINARY"], "check", str(program), "--diag-format", "json"],
        text=True,
        capture_output=True,
        timeout=30,
    )
    if proc.returncode != int(bool(expected)):
        raise AssertionError((proc.returncode, proc.stdout, proc.stderr))
    diagnostics, _ = json.JSONDecoder().raw_decode(proc.stderr)
    actual = [(d["line"], d["code"]) for d in diagnostics]
    if sorted(actual) != sorted(expected):
        raise AssertionError((actual, expected))
    if message and not any(message in d["message"] for d in diagnostics):
        raise AssertionError((message, diagnostics))


def truth_table() -> None:
    rng = random.Random(27619)
    universe = set(itertools.product((None, True, False), repeat=2))
    samples = [
        ("_", {None, True, False}),
        ("Bit(_)", {True, False}),
        ("Bit(true)", {True}),
        ("Bit(false)", {False}),
        ("Nil()", {None}),
    ]
    lines = ["enum Token { Bit(Bool) Nil(Void) }", "struct Pair { a: Token b: Token }"]
    expected = []
    for i in range(72):
        lines.extend([f"fn f{i}(p: Pair) -> Int {{", "  return match p {"])
        start = len(lines)
        remaining = universe.copy()
        for j in range(7):
            (a, xs), (b, ys) = rng.choices(samples, k=2)
            guarded = rng.randrange(4) == 0
            if not remaining.intersection(itertools.product(xs, ys)):
                expected.append((len(lines) + 1, "NBL-T111"))
            if not guarded:
                remaining.difference_update(itertools.product(xs, ys))
            fields = [f"a: {a}", f"b: {b}"]
            if j % 2:
                fields.reverse()
            guard = " if true" if guarded else ""
            lines.append(f"    {{ {', '.join(fields)} }}{guard} => {j},")
        if remaining:
            expected.append((start, "NBL-T114"))
        lines.extend(["  }", "}"])
    check("\n".join(lines), expected)


def limits() -> None:
    deep = "{ a: " * 600 + "_" + " }" * 600
    check(f"fn f() {{ let {deep} = value }}", [(1, "NBL-PAR900")], "nesting too deep")
    check(f"fn f() {{ match p {{ {deep} => {{}} }} }}", [(1, "NBL-PAR900")], "nesting too deep")

    for test in ("true", "Bit(x)"):
        check(
            f"fn f() {{ let {{ a: {{ b: {test} }} }} = v }}",
            [(1, "NBL-PAR900")],
            "let destructuring requires irrefutable field bindings",
        )
    check("fn f() { let { a: {} } = v }", [(1, "NBL-PAR900")], "at least one field")

    def wide(width: int, arms: str) -> str:
        fields = " ".join(f"f{i}: Bool" for i in range(width))
        return f"struct Wide {{ {fields} }}\nfn f(v: Wide) -> Int {{ return match v {{ {arms} }} }}"

    # Cover 2**96 values using 97 arms. The last one is useful only when
    # every field is false. No product of all field possibilities is needed.
    arms = " ".join(f"{{ f{i}: true }} => {i}," for i in range(96))
    check(wide(96, arms + " _ => 96,"), [])
    tests = ", ".join(f"f{i}: true" for i in range(520))
    check(wide(520, f"{{ {tests} }} => 0, _ => 1,"), [(2, "NBL-T211")])

    # Put all first components before their partners in the decision order.
    # This shape grows exponentially even when all suffixes are interned.
    order = ", ".join(f"f{i}: true" for i in range(36))
    pairs = " ".join(f"{{ f{i}: true, f{i + 18}: true }} => {i}," for i in range(18))
    check(wide(36, f"{{ {order} }} => 42, {pairs} _ => 0,"), [(2, "NBL-T211")])

    # Short source patterns can also expand exponentially through a generic
    # payload. Projected type size must be limited before materialization.
    declaration = (
        "struct Both<T, U> { a: T b: U }\n"
        "enum Grow<T> { Next(Grow<Both<T,T>>) Stop(Void) }\n"
    )
    for depth in (5, 17):
        path = "Next(" * depth + "Stop()" + ")" * depth
        check(
            declaration + f"fn f(v: Grow<Int>) -> Int {{ return match v {{ {path} => 1, _ => 0 }} }}",
            [] if depth == 5 else [(3, "NBL-T211")],
        )


if __name__ == "__main__":
    truth_table()
    limits()
    print("recursive-coverage-ok")
