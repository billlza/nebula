from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from tests.lib import runner


def _case(
    case_id: str,
    *,
    preconditions: dict[str, object] | None = None,
    expect_rc: int = 0,
    tags: list[str] | None = None,
) -> dict[str, object]:
    return {
        "id": case_id,
        "suite": "test",
        "tags": tags or [],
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


class RunnerStatusTests(unittest.TestCase):
    def test_progress_is_line_delimited_and_excludes_step_data(self) -> None:
        progress = io.StringIO()
        cfg = self._config(Path(__file__).resolve().parents[1])
        cfg.progress = progress
        name = "TST-line\r\n::warning::\x1b[0m"
        case = _case(
            name,
            preconditions={
                "tools": ["nebula-missing-progress-tool"],
                "reason": "runtime-specific detail",
            },
        )
        (result,) = runner.run_cases([case], cfg)
        self.assertEqual("skipped", result["status"])
        self.assertEqual(
            [
                f"[case 1/1] start {json.dumps(name)}",
                f"[case 1/1] skipped {json.dumps(name)} {result['duration_ms']}ms",
            ],
            progress.getvalue().splitlines(),
        )

    def _config(self, tests_root: Path) -> runner.RunnerConfig:
        return runner.RunnerConfig(
            binary=Path(sys.executable),
            tests_root=tests_root,
            keep_temp=False,
        )

    def test_sandbox_output_directories_are_private(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "fixtures").mkdir()
            sandbox = runner.make_case_sandbox("TST-PRIVATE-DIRS", root)
            self.addCleanup(runner.cleanup_case_sandbox, sandbox)
            for name in ("generated_cpp", "artifacts", "work"):
                directory = sandbox / name
                self.assertTrue(directory.is_dir())
                if os.name == "posix":
                    self.assertEqual(directory.stat().st_mode & 0o077, 0, directory)

    def test_unmet_platform_tool_and_env_preconditions_skip_before_sandbox(self) -> None:
        case = _case(
            "TST-DECLARED-SKIP",
            preconditions={
                "platforms": ["windows"],
                "architectures": ["arm64"],
                "tools": ["nebula-status-missing-tool"],
                "env": ["NEBULA_STATUS_MISSING_ENV"],
                "reason": "requires hosted status dependencies",
            },
        )
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            with (
                mock.patch.object(runner, "_current_platform", return_value="macos"),
                mock.patch.object(runner, "_current_architecture", return_value="x86_64"),
                mock.patch.object(runner.shutil, "which", return_value=None),
                mock.patch.dict(os.environ, {"NEBULA_STATUS_MISSING_ENV": ""}),
                mock.patch.object(runner, "make_case_sandbox") as make_sandbox,
                mock.patch.object(runner, "run_step") as run_step,
            ):
                results = runner.run_cases([case], self._config(Path(temp_dir)))

        make_sandbox.assert_not_called()
        run_step.assert_not_called()
        self.assertEqual(1, len(results))
        result = results[0]
        self.assertEqual("skipped", result["status"])
        self.assertEqual(0, result["rc"])
        self.assertEqual([], result["steps"])
        self.assertIn("requires hosted status dependencies", result["skip_reason"])
        self.assertIn("platform=macos", result["skip_reason"])
        self.assertIn("architecture=x86_64", result["skip_reason"])
        self.assertIn("missing tools", result["skip_reason"])
        self.assertIn("missing environment", result["skip_reason"])

    def test_satisfied_preconditions_execute_normally(self) -> None:
        case = _case(
            "TST-SATISFIED-PRECONDITION",
            preconditions={
                "platforms": ["macos"],
                "architectures": ["arm64"],
                "tools": ["git"],
                "env": ["NEBULA_STATUS_PRESENT_ENV"],
                "reason": "requires local test dependencies",
            },
        )
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            with (
                mock.patch.object(runner, "_current_platform", return_value="macos"),
                mock.patch.object(runner, "_current_architecture", return_value="arm64"),
                mock.patch.object(runner.shutil, "which", return_value="/usr/bin/git"),
                mock.patch.dict(os.environ, {"NEBULA_STATUS_PRESENT_ENV": "present"}),
                mock.patch.object(runner, "make_case_sandbox", return_value=sandbox),
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(runner, "run_step", return_value=_step_result(0)) as run_step,
                mock.patch.object(runner, "cleanup_case_sandbox") as cleanup,
            ):
                results = runner.run_cases([case], self._config(Path(temp_dir)))

        run_step.assert_called_once()
        cleanup.assert_called_once_with(sandbox)
        self.assertEqual("passed", results[0]["status"])
        self.assertEqual("", results[0]["skip_reason"])

    def test_case_execution_override_is_scoped_to_its_tag(self) -> None:
        case = _case("TST-FREESTANDING-TOOLCHAIN-ENV", tags=["toolchain"])
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            toolchain_root = Path(temp_dir) / "toolchain"
            toolchain_root.mkdir()
            config = runner.RunnerConfig(
                binary=Path(sys.executable),
                tests_root=Path(temp_dir),
                keep_temp=False,
                case_execution_overrides=(
                    runner.CaseExecutionOverride(
                        tag="toolchain",
                        binary=toolchain_root / "nebula",
                        environment=(("TOOLCHAIN_ROOT", str(toolchain_root)),),
                    ),
                ),
                removed_step_environment=("NEBULA_FREESTANDING_TOOLCHAIN_ROOT",),
            )
            with (
                mock.patch.object(runner, "make_case_sandbox", return_value=sandbox),
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(
                    runner,
                    "run_step",
                    return_value=_step_result(0),
                ) as run_step,
                mock.patch.object(runner, "cleanup_case_sandbox"),
            ):
                result = runner.run_cases([case], config)[0]

        self.assertEqual("passed", result["status"])
        self.assertEqual(
            ("NEBULA_FREESTANDING_TOOLCHAIN_ROOT",),
            run_step.call_args.kwargs["removed_env"],
        )
        environment = run_step.call_args.kwargs["extra_env"]
        self.assertEqual(
            str(toolchain_root),
            environment["TOOLCHAIN_ROOT"],
        )
        self.assertEqual(
            toolchain_root / "nebula",
            run_step.call_args.args[1],
        )

    def test_case_execution_override_does_not_leak_to_an_untagged_case(self) -> None:
        case = _case("TST-NO-FREESTANDING-OVERRIDE")
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            config = runner.RunnerConfig(
                binary=Path(sys.executable),
                tests_root=Path(temp_dir),
                keep_temp=False,
                case_execution_overrides=(
                    runner.CaseExecutionOverride(
                        tag="toolchain",
                        binary=Path(temp_dir) / "private-nebula",
                        environment=(("TOOLCHAIN_ROOT", temp_dir),),
                    ),
                ),
                removed_step_environment=("NEBULA_FREESTANDING_TOOLCHAIN_ROOT",),
            )
            with (
                mock.patch.object(runner, "make_case_sandbox", return_value=sandbox),
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(
                    runner,
                    "run_step",
                    return_value=_step_result(0),
                ) as run_step,
                mock.patch.object(runner, "cleanup_case_sandbox"),
            ):
                result = runner.run_cases([case], config)[0]

        self.assertEqual("passed", result["status"])
        self.assertEqual(Path(sys.executable), run_step.call_args.args[1])
        self.assertNotIn("TOOLCHAIN_ROOT", run_step.call_args.kwargs["extra_env"])

    def test_output_and_return_code_never_infer_a_skip(self) -> None:
        case = _case("TST-NO-INFERRED-SKIP")
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            with (
                mock.patch.object(runner, "make_case_sandbox", return_value=sandbox),
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(
                    runner,
                    "run_step",
                    return_value=_step_result(0, output="platform-unsupported-skip\n"),
                ),
                mock.patch.object(runner, "cleanup_case_sandbox"),
            ):
                result = runner.run_cases([case], self._config(Path(temp_dir)))[0]

        self.assertEqual("passed", result["status"])
        self.assertEqual("", result["skip_reason"])

    def test_reserved_rc_125_is_infrastructure_error_and_aborts_suite(self) -> None:
        cases = [
            _case("TST-RC125", expect_rc=125),
            _case("TST-MUST-NOT-RUN"),
        ]
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            with (
                mock.patch.object(
                    runner,
                    "make_case_sandbox",
                    return_value=sandbox,
                ) as make_sandbox,
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(
                    runner,
                    "run_step",
                    return_value=_step_result(125, output="partial output\n"),
                ) as run_step,
                mock.patch.object(runner, "cleanup_case_sandbox") as cleanup,
            ):
                results = runner.run_cases(cases, self._config(Path(temp_dir)))

        self.assertEqual(1, make_sandbox.call_count)
        self.assertEqual(1, run_step.call_count)
        cleanup.assert_not_called()
        self.assertEqual(1, len(results))
        result = results[0]
        self.assertEqual("infrastructure_error", result["status"])
        self.assertEqual(125, result["rc"])
        self.assertIn("reserved test-infrastructure code 125", result["infrastructure_error"])
        self.assertIn("partial output", result["output"])

    def test_invoker_infrastructure_context_forces_reserved_nonzero_rc(self) -> None:
        case = _case("TST-INVOKER-INFRASTRUCTURE")
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            with (
                mock.patch.object(runner, "make_case_sandbox", return_value=sandbox),
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(
                    runner,
                    "run_step",
                    return_value=_step_result(
                        0,
                        infrastructure_error="injected launcher failure",
                    ),
                ),
                mock.patch.object(runner, "cleanup_case_sandbox") as cleanup,
            ):
                result = runner.run_cases([case], self._config(Path(temp_dir)))[0]

        cleanup.assert_not_called()
        self.assertEqual("infrastructure_error", result["status"])
        self.assertEqual(125, result["rc"])
        self.assertEqual("injected launcher failure", result["infrastructure_error"])

    def test_cleanup_failure_is_nonzero_infrastructure_error_and_aborts(self) -> None:
        cases = [_case("TST-CLEANUP-ERROR"), _case("TST-MUST-NOT-RUN")]
        with tempfile.TemporaryDirectory(prefix="nebula-status-runner-") as temp_dir:
            sandbox = Path(temp_dir) / "sandbox"
            sandbox.mkdir()
            with (
                mock.patch.object(
                    runner,
                    "make_case_sandbox",
                    return_value=sandbox,
                ) as make_sandbox,
                mock.patch.object(runner, "_python_shim_dir", return_value=sandbox),
                mock.patch.object(
                    runner,
                    "run_step",
                    return_value=_step_result(0),
                ) as run_step,
                mock.patch.object(
                    runner,
                    "cleanup_case_sandbox",
                    side_effect=OSError("injected cleanup failure"),
                ),
            ):
                results = runner.run_cases(cases, self._config(Path(temp_dir)))

        self.assertEqual(1, make_sandbox.call_count)
        self.assertEqual(1, run_step.call_count)
        self.assertEqual(1, len(results))
        result = results[0]
        self.assertEqual("infrastructure_error", result["status"])
        self.assertEqual(125, result["rc"])
        self.assertIn("injected cleanup failure", result["infrastructure_error"])


if __name__ == "__main__":
    unittest.main()
