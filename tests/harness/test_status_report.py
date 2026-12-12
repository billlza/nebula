from __future__ import annotations

import json
import unittest
from xml.etree import ElementTree as ET

from tests.lib.report import render_json, render_junit, render_perf_json, render_text


class StatusReportTests(unittest.TestCase):
    def _results(self) -> list[dict[str, object]]:
        base = {
            "suite": "test",
            "duration_ms": 1,
            "matched_assertions": 0,
            "budget_warning_count": 0,
            "sandbox": "",
            "steps": [],
            "output": "",
            "fail_reason": "",
            "skip_reason": "",
            "infrastructure_error": "",
        }
        return [
            {**base, "id": "PASS", "status": "passed", "rc": 0},
            {
                **base,
                "id": "FAIL",
                "status": "failed",
                "rc": 1,
                "fail_reason": "assertion failed",
            },
            {
                **base,
                "id": "SKIP",
                "status": "skipped",
                "rc": 0,
                "skip_reason": "declared dependency unavailable",
            },
            {
                **base,
                "id": "ERROR",
                "status": "infrastructure_error",
                "rc": 125,
                "fail_reason": "test infrastructure failed",
                "infrastructure_error": "launcher ownership lost",
            },
        ]

    def test_text_json_perf_and_junit_preserve_all_four_statuses(self) -> None:
        results = self._results()

        text_report = render_text(results)
        self.assertIn(
            "passed: 1 failed: 1 skipped: 1 infrastructure_error: 1",
            text_report,
        )
        for prefix in ("PASS PASS", "FAIL FAIL", "SKIP SKIP", "ERROR ERROR"):
            self.assertIn(prefix, text_report)

        json_report = json.loads(render_json(results))
        self.assertEqual(
            ["passed", "failed", "skipped", "infrastructure_error"],
            [result["status"] for result in json_report],
        )

        perf_report = json.loads(render_perf_json(results))
        self.assertEqual(
            {
                "cases": 4,
                "passed": 1,
                "failed": 1,
                "skipped": 1,
                "infrastructure_error": 1,
                "total_duration_ms": 4,
                "mean_duration_ms": 1.0,
            },
            perf_report["summary"],
        )
        self.assertEqual(1, perf_report["by_suite"][0]["skipped"])
        self.assertEqual(1, perf_report["by_suite"][0]["infrastructure_error"])

        junit = ET.fromstring(render_junit(results))
        self.assertEqual("1", junit.get("failures"))
        self.assertEqual("1", junit.get("errors"))
        self.assertEqual("1", junit.get("skipped"))
        cases = {case.get("name"): case for case in junit.findall("testcase")}
        self.assertIsNotNone(cases["FAIL"].find("failure"))
        self.assertIsNotNone(cases["SKIP"].find("skipped"))
        self.assertIsNotNone(cases["ERROR"].find("error"))
        self.assertEqual(
            "declared dependency unavailable",
            cases["SKIP"].find("skipped").get("message"),
        )

    def test_reporters_reject_invalid_skip_and_infrastructure_states(self) -> None:
        invalid_skip = self._results()[2]
        invalid_skip["skip_reason"] = ""
        with self.assertRaisesRegex(ValueError, "non-empty reason"):
            render_json([invalid_skip])

        invalid_infrastructure = self._results()[3]
        invalid_infrastructure["rc"] = 0
        with self.assertRaisesRegex(ValueError, "nonzero integer rc"):
            render_json([invalid_infrastructure])


if __name__ == "__main__":
    unittest.main()
