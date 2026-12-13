"""Check function and variant lookup across compilation units with different imports."""

import json
import os
import subprocess
from pathlib import Path

PROJECT = Path("work/visibility")
SRC = PROJECT / "src"
ENTRY = SRC / "main.nb"
MAIN = """module main
import red
import blue
import bridge

enum Box<T> {
  Keep(T)
  Clear(Void)
}

fn unwrap(box: Box<Int>) -> Int {
  match box {
    Clear => { return 0 }
    Keep(value) => { return value }
  }
}

fn None() -> Int {
  return 11
}

fn main() -> Void {
  let num = Pick(5)
  let word = Pick("word")
  let boxed = Keep(23)
  let read = read_number
  expect_eq(read(num), 5)
  num = match boxed {
    Keep(i) => Pick(i),
    Clear => Pick(0),
  }
  expect_eq(read(match boxed {
    Keep(i) => num,
    Clear => Pick(0),
  }), 23)
  expect_eq(None(), 11)
  expect_eq(unwrap(boxed), 23)
  expect_eq(unwrap(Clear), 0)
  expect_eq(from_bridge(), 9)
  print(read_word(word))
}
"""
RED = """module red

struct Common { n: Int }

fn echo_value() -> Int {
  return 1
}

enum Number {
  None(Void)
  Pick(Int)
}

fn read_number(x: Number) -> Int {
  match x {
    Pick(v) => { return v }
    None => { return 0 }
  }
}
"""
BLUE = """module blue

struct Common { s: String }

fn echo_value() -> Int {
  return 2
}

enum Word {
  Pick(String)
  None(Void)
}

fn read_word(x: Word) -> String {
  match x {
    Pick(v) => { return v }
    None => { return "empty" }
  }
}
"""
HIDDEN = """module hidden

enum Other {
  Pick(Int)
  None(Void)
}

fn from_hidden() -> Int {
  let local = Pick(9)
  match local {
    Pick(v) => { return v }
    None => { return 0 }
  }
}
"""
BRIDGE = """module bridge
import hidden

fn from_bridge() -> Int {
  return from_hidden()
}
"""


def setup() -> None:
    SRC.mkdir(parents=True)
    (PROJECT / "nebula.toml").write_text(
        'schema_version = 1\n[package]\nname = "choices"\nentry = "src/main.nb"\nsrc_dir = "src"\n',
        encoding="utf-8",
    )
    for name, source in (
        ("red", RED),
        ("blue", BLUE),
        ("hidden", HIDDEN),
        ("bridge", BRIDGE),
    ):
        (SRC / f"{name}.nb").write_text(source, encoding="utf-8")


def reject(source: str, code: str, message: str) -> None:
    ENTRY.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [
            os.environ["NEBULA_BINARY"],
            "check",
            str(PROJECT),
            "--diag-format",
            "json",
            "--diag-view",
            "raw",
        ],
        capture_output=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 1:
        raise AssertionError(
            f"expected {code}, got exit {result.returncode} for {source}"
        )
    rows = json.loads(result.stderr)
    found = [(row["severity"], row["code"], row["message"]) for row in rows]
    if found != [("error", code, message)] or not ENTRY.samefile(rows[0]["path"]):
        raise AssertionError(f"expected {code} {message}, got {rows}")


def check_resolutions() -> None:
    imports = "module main\nimport red\nimport blue\nimport bridge\n"
    unsafe = "@unsafe\nfn raw(x: Int) -> Int {\n  return x\n}\n"
    ambiguous = (
        "ambiguous function name: echo_value "
        "(candidates: choices::red::echo_value, choices::blue::echo_value)"
    )
    for expression, code, message in (
        ("Pick(true)", "NBL-T061", "variant payload type mismatch for Pick"),
        ("from_hidden()", "NBL-T052", "unknown callee: from_hidden"),
        ("echo_value", "NBL-T097", ambiguous),
        ("echo_value()", "NBL-T097", ambiguous),
        ("None", "NBL-T099", "cannot infer enum type argument for variant: None"),
        ("raw(1)", "NBL-U001", "unsafe callable requires unsafe context: raw"),
        (
            "indirect(1)",
            "NBL-U001",
            "unsafe callable requires unsafe context: indirect",
        ),
        (
            "Common(7)",
            "NBL-T098",
            (
                "ambiguous constructor name: Common "
                "(candidates: choices::red::Common, choices::blue::Common)"
            ),
        ),
    ):
        reject(
            imports + unsafe + "fn main() -> Void {\n  let indirect = raw\n"
            f"  let value = {expression}\n}}\n",
            code,
            message,
        )
    # Variant diagnostics use qualified-name order regardless of module discovery order.
    for modules in ("red\nimport hidden", "hidden\nimport red"):
        reject(
            f"module main\nimport {modules}\nimport blue\n"
            "fn main() -> Void {\n  let value = Pick(7)\n}\n",
            "NBL-T098",
            "ambiguous enum variant constructor: Pick "
            "(candidates: choices::hidden::Other::Pick, choices::red::Number::Pick)",
        )
    reject(
        "module main\nimport blue\nimport red\n"
        "fn type_check(x: Common) -> Void {\n}\nfn main() -> Void {\n}\n",
        "NBL-T096",
        "ambiguous type name: Common (candidates: choices::blue::Common, choices::red::Common)",
    )
    reject(
        "module main\nimport red\nfn Pick(n: Int) -> Int {\n  return n\n}\n"
        "fn main() -> Void {\n  let value = Pick(7)\n}\n",
        "NBL-T098",
        "ambiguous callee: Pick resolves to both a type and a function",
    )


if __name__ == "__main__":
    setup()
    check_resolutions()
    ENTRY.write_text(MAIN, encoding="utf-8")
    print("visibility-ok")
