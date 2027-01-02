from __future__ import annotations

import json
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from tests.lib.assertions import evaluate_step_assertions
from tests.lib.report import render_json, render_junit, render_perf_json, render_text


class StatusReportTests(unittest.TestCase):
    def test_budget_counts_text_and_json_from_nested_commands_once(self) -> None:
        text = (
            "note:1:1: NBL-PR001: preflight exceeded 200ms/file budget "
            "[stage=preflight, risk=low, category=cli]"
        )
        nested = text.replace("note:", "note:C:\\project files\\main.nb:")
        output = "\n".join(
            [
                text,
                json.dumps(
                    [{"severity": "note", "code": "NBL-PR001", "message": text}]
                ),
                nested + "\r",
                "client emitted NBL-PR001",
                "note:1:1: NBL-PR002: unrelated note [stage=preflight]",
                "note:1:1: NBL-PR001: example in program output",
            ]
        )
        result = evaluate_step_assertions({}, {"rc": 0, "output": output}, Path("."))
        self.assertTrue(result["ok"])
        self.assertEqual(3, result["budget_warning_count"])
        self.assertEqual(1, result["diag_count"])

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
        self.assertIsNotNone(cases["ERROR"].find("error"))
        skipped = cases["SKIP"].find("skipped")
        if skipped is None:
            self.fail("JUnit omitted the skipped element")
        self.assertEqual("declared dependency unavailable", skipped.get("message"))

    def test_perf_summary_preserves_prefixed_records_and_ignores_noise(self) -> None:
        results = self._results()
        results[0]["output"] = (
            'log: {"cache_report":{"disk_hits":2,"cross_stage_reused":3}}\r\n'
            'log: {"cache_report":{"disk_hits":5,"cross_stage_reused":7}}\r\n'
            'note: {"grouping_total_ms":11,"grouping_index_ms":1,'
            '"grouping_rank_ms":2,"grouping_root_cause_v2_ms":3,'
            '"grouping_emit_ms":5,"grouping_budget_fallback":true}'
        )
        results[1]["output"] = (
            "diagnostic: grouping-perf: total-ms=13 index-ms=2 rank-ms=3 "
            "root-cause-v2-ms=3 emit-ms=5 budget-fallback=off\n"
        )
        results[2]["output"] = "ordinary output\n" * 100
        results[3]["output"] = 'grouping-perf: incomplete\n{"cache_report":{'

        report = json.loads(render_perf_json(results))
        self.assertEqual(10, report["cross_stage_signals"]["cross_stage_reused_total"])
        cache = report["disk_cache_signals"]
        self.assertEqual(1, cache["cases_with_cache_report"])
        self.assertEqual(2, cache["cases"][0]["cache_report_samples"])
        self.assertEqual(7, cache["disk_hits_total"])
        grouped = report["grouped_diagnostic_signals"]
        self.assertEqual(2, grouped["grouping_summary_samples_total"])
        self.assertEqual(24, grouped["grouping_total_ms_total"])
        self.assertEqual(1, grouped["grouping_budget_fallback_total"])
        self.assertEqual(["FAIL", "PASS"], [row["id"] for row in grouped["cases"]])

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
