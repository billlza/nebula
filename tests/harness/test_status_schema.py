from __future__ import annotations

from pathlib import Path
import re
import tempfile
import textwrap
import unittest

from tests.lib.case_loader import CaseLoadError, load_cases


REPO_ROOT = Path(__file__).resolve().parents[2]
TESTS_ROOT = REPO_ROOT / "tests"


_OUTPUT_SKIP_MARKER_PATTERNS = (
    re.compile(r"(?im)^\s*print\s*\([^\n]*skip[^\n]*\)"),
    re.compile(
        r"(?im)(?:^|(?:&&|\|\||[;&|])\s*)\s*"
        r"(?:then\s+|do\s+|else\s+)?"
        r"(?:echo|printf)\b[^\n]*skip[^\n]*"
    ),
)


def _output_skip_markers(script: str) -> list[tuple[int, str]]:
    matches: list[tuple[int, str]] = []
    for pattern in _OUTPUT_SKIP_MARKER_PATTERNS:
        for match in pattern.finditer(script):
            line_number = script.count("\n", 0, match.start()) + 1
            matches.append((line_number, match.group(0).strip()))
    return sorted(matches)


def _case(
    case_id: str,
    *,
    preconditions: dict[str, object] | None = None,
    expect_rc: int = 0,
) -> dict[str, object]:
    return {
        "id": case_id,
        "suite": "test",
        "preconditions": preconditions or {},
        "steps": [{"kind": "shell", "run": "ignored", "expect_rc": expect_rc}],
    }


def _step_result(
    rc: int,
    *,
    output: str = "",
    infrastructure_error: str = "",
) -> dict[str, object]:
    return {
        "kind": "shell",
        "cmd": ["ignored"],
        "cmd_str": "ignored",
        "rc": rc,
        "output": output,
        "duration_ms": 1,
        "timed_out": False,
        "infrastructure_error": infrastructure_error,
    }


class CasePreconditionSchemaTests(unittest.TestCase):
    def _write_manifest(self, cases_root: Path, manifest: str) -> None:
        case_dir = cases_root / "test" / "TST-STATUS-SCHEMA"
        case_dir.mkdir(parents=True)
        (case_dir / "case.toml").write_text(
            textwrap.dedent(manifest).strip() + "\n",
            encoding="utf-8",
        )

    def _assert_manifest_error(self, manifest: str, expected: str) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-status-schema-") as temp_dir:
            cases_root = Path(temp_dir) / "cases"
            self._write_manifest(cases_root, manifest)
            with self.assertRaises(CaseLoadError) as raised:
                load_cases(cases_root)
        self.assertIn(expected, str(raised.exception))

    def test_valid_preconditions_are_preserved_without_coercion(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-status-schema-") as temp_dir:
            cases_root = Path(temp_dir) / "cases"
            self._write_manifest(
                cases_root,
                """
                id = "TST-STATUS-SCHEMA"
                suite = "test"

                [preconditions]
                platforms = ["linux", "macos"]
                architectures = ["arm64", "x86_64"]
                tools = ["git"]
                env = ["NEBULA_STATUS_TOKEN"]
                reason = "requires the hosted status fixture"

                [[steps]]
                kind = "shell"
                run = "exit 0"
                expect_rc = 0
                """,
            )
            case = load_cases(cases_root)[0]

        self.assertEqual(
            {
                "platforms": ["linux", "macos"],
                "architectures": ["arm64", "x86_64"],
                "tools": ["git"],
                "env": ["NEBULA_STATUS_TOKEN"],
                "reason": "requires the hosted status fixture",
            },
            case["preconditions"],
        )

    def test_preconditions_are_closed_typed_and_require_a_reason(self) -> None:
        invalid_fragments = (
            (
                """
                [preconditions]
                env = ["NEBULA_STATUS_TOKEN"]
                """,
                "missing required field: `reason`",
            ),
            (
                """
                [preconditions]
                reason = "declared but unconstrained"
                """,
                "at least one of `platforms`, `architectures`, `tools`, or `env` is required",
            ),
            (
                """
                [preconditions]
                env = []
                reason = "empty requirement"
                """,
                "`env` must be a non-empty list",
            ),
            (
                """
                [preconditions]
                tools = "git"
                reason = "wrong type"
                """,
                "`tools` must be list, got str",
            ),
            (
                """
                [preconditions]
                platforms = ["darwin"]
                reason = "unknown platform spelling"
                """,
                "unsupported platform `darwin`",
            ),
            (
                """
                [preconditions]
                architectures = ["amd64"]
                reason = "unknown architecture spelling"
                """,
                "unsupported architecture `amd64`",
            ),
            (
                """
                [preconditions]
                env = ["NEBULA_STATUS_TOKEN"]
                output_contains = "skip"
                reason = "unknown field"
                """,
                "unknown field: `output_contains`",
            ),
        )
        for fragment, expected in invalid_fragments:
            with self.subTest(expected=expected):
                self._assert_manifest_error(
                    f"""
                    id = "TST-STATUS-SCHEMA"
                    suite = "test"
                    {fragment}

                    [[steps]]
                    kind = "shell"
                    run = "exit 0"
                    """,
                    expected,
                )


class ShellSkipMarkerContractTests(unittest.TestCase):
    def test_case_shell_steps_do_not_emit_output_driven_skip_markers(self) -> None:
        violations: list[str] = []
        shell_step_count = 0
        for case in load_cases(TESTS_ROOT / "cases"):
            for step_index, step in enumerate(case["steps"], start=1):
                if step["kind"] != "shell":
                    continue
                shell_step_count += 1
                for line_number, marker in _output_skip_markers(step["run"]):
                    violations.append(
                        f"{case['id']} step {step_index} line {line_number}: {marker}"
                    )

        self.assertGreater(shell_step_count, 0)
        self.assertEqual(
            [],
            violations,
            "shell cases must declare skips through preconditions, not output:\n"
            + "\n".join(violations),
        )

    def test_marker_detector_ignores_skip_assertions_but_finds_output_calls(self) -> None:
        assertions = """
if "device-skip-no-hardware" in result.stdout:
    raise SystemExit("unexpected output")
self.assertIn("skipped", payload["status"])
"""
        self.assertEqual([], _output_skip_markers(assertions))
        self.assertTrue(_output_skip_markers('print("dependency-live-skip")'))
        self.assertTrue(_output_skip_markers('  echo "dependency-live-skip"'))
        self.assertTrue(_output_skip_markers("if false; then printf 'live-skip\\n'; fi"))


if __name__ == "__main__":
    unittest.main()
