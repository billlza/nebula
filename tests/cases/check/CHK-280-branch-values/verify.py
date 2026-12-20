"""Check data-flow identity in the compiler's public diagnostic IR."""

import os
import re
import subprocess
from functools import cache
from pathlib import Path


@cache
def dump(source: str) -> str:
    result = subprocess.run(
        [
            os.environ["NEBULA_BINARY"],
            "check",
            str(Path(os.environ["NEBULA_REPO_ROOT"]) / "tests" / "fixtures" / source),
            "--dump-cfg-ir",
            "--profile",
            "deep",
            "--warnings-as-errors",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=45,
    )
    if result.returncode:
        raise AssertionError(result.stdout)
    return result.stdout


def function(source: str, name: str) -> str:
    output = dump(source)
    marker = f"cfg_ir: fn {name} entry="
    if output.count(marker) != 1:
        raise AssertionError(output)
    return output.split(marker)[1].split("cfg_ir: fn ")[0]


def join(body: str, binding: str) -> tuple[str, set[str]]:
    # Check incoming edge labels against the block's actual predecessors.
    # Numeric IDs are intentionally not fixed by this test.
    for block in re.split(r"\n  bb\d+ preds=", body)[1:]:
        match = re.search(rf"(%\d+)\({binding}\) : Int = phi ([^\n]+)", block)
        if not match:
            continue
        incoming = re.findall(r"\[(bb\d+) -> (%\d+)\]", match[2])
        predecessors = re.findall(r"bb\d+", block.split("]")[0])
        if len(incoming) != 2 or sorted(pred for pred, _ in incoming) != sorted(predecessors):
            raise AssertionError(body)
        return match[1], {value for _, value in incoming}
    raise AssertionError(f"missing merge for {binding} in\n{body}")


def verify() -> None:
    match = function("nested_pattern_payloads.nb", "value")
    result, sources = join(match, r"__nebula_match_result_\d+")
    assignments = re.findall(r"(%\d+)\(__nebula_match_result_\d+\) : Int = (?:binop|enum_payload)", match)
    if len(assignments) != 2 or set(assignments) != sources or f"construct Result({result})" not in match:
        raise AssertionError(match)

    partial = function("branch_values.nb", "partial")
    result, sources = join(partial, "n")
    constants = re.findall(r"(%\d+)\(n\) : Int = const_i64 (?:40|42)\b", partial)
    if len(constants) != 2 or set(constants) != sources or f"term: ret {result}\n" not in partial:
        raise AssertionError(partial)

    closure = function("branch_values.nb", "capture")
    result, sources = join(closure, "n")
    values = re.findall(r"(%\d+)\(n\) : Int = const_i64 (?:1|2)\b", closure)
    if len(values) != 2 or set(values) != sources or not re.search(rf"= closure .+\({result}\)", closure):
        raise AssertionError(closure)

    fork = function("branch_values.nb", "fork")
    initial = re.search(r"(%\d+)\(n\) : Int = const_i64 40\b", fork)
    if not initial or f"binop {initial[1]} + " not in fork:
        raise AssertionError(fork)

    complete = function("branch_values.nb", "all_return")
    if complete.count("term: ret ") != 2 or "phi " in complete:
        raise AssertionError(complete)

    terminated = function("branch_values.nb", "early")
    if "phi " in terminated or terminated.count("term: ret ") != 2:
        raise AssertionError(terminated)
    original = re.search(r"(%\d+)\(n\) : Int = const_i64 40\b", terminated)
    if not original or f"term: ret {original[1]}\n" not in terminated:
        raise AssertionError(terminated)


if __name__ == "__main__":
    verify()
    print("branch-values-ok")
