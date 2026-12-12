from __future__ import annotations

import re
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def job_body(workflow: str, job_name: str) -> str:
    match = re.search(
        rf"^  {re.escape(job_name)}:\n(?P<body>(?:^(?:    .*|\s*)$\n?)*)",
        workflow,
        flags=re.MULTILINE,
    )
    if match is None:
        raise AssertionError(f"workflow is missing job {job_name}")
    return match.group("body")


class WorkflowQualityGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cmake = (REPO_ROOT / "CMakeLists.txt").read_text(encoding="utf-8")
        cls.cmake_tests = (REPO_ROOT / "cmake" / "NebulaTests.cmake").read_text(
            encoding="utf-8"
        )
        cls.release = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        cls.contract = (
            REPO_ROOT / ".github" / "workflows" / "contract-tests.yml"
        ).read_text(encoding="utf-8")

    def test_gap_analysis_is_a_hard_dependency_of_contract_and_release_jobs(self) -> None:
        for workflow in (self.release, self.contract):
            body = job_body(workflow, "universe-os-gap-analysis")
            self.assertNotIn("continue-on-error", body)
            self.assertIn("tests/universe_os_gap_analysis/.python-version", body)
            self.assertIn("tests/universe_os_gap_analysis/requirements.txt", body)
            self.assertIn("python3 -W error -m unittest discover", body)
            self.assertIn("-s tests/universe_os_gap_analysis", body)
        self.assertIn("needs: [meta, universe-os-gap-analysis]", job_body(self.release, "build-assets"))
        self.assertIn("needs: universe-os-gap-analysis", job_body(self.contract, "contract-tests"))

    def test_module_size_policy_is_a_hard_dependency_of_contract_and_release_jobs(self) -> None:
        for workflow in (self.release, self.contract):
            body = job_body(workflow, "universe-os-gap-analysis")
            self.assertNotIn("continue-on-error", body)
            self.assertIn("-W error -m unittest discover", body)
            self.assertIn("-p test_module_size_policy.py", body)
            self.assertIn("python3 -W error scripts/check_module_size.py", body)
        self.assertIn(
            "needs: [meta, universe-os-gap-analysis]",
            job_body(self.release, "build-assets"),
        )
        self.assertIn(
            "needs: universe-os-gap-analysis",
            job_body(self.contract, "contract-tests"),
        )

    def test_cmake_registers_the_module_size_checker_as_a_test(self) -> None:
        self.assertIn("include(cmake/NebulaTests.cmake)", self.cmake)
        self.assertIn("NAME nebula-module-size-policy", self.cmake_tests)
        self.assertIn("${Python3_EXECUTABLE} -W error", self.cmake_tests)
        self.assertIn("scripts/check_module_size.py", self.cmake_tests)

    def test_cmake_contract_suite_uses_bounded_stable_shards(self) -> None:
        self.assertIn("foreach(_nebula_contract_shard RANGE 1 4)", self.cmake_tests)
        self.assertIn(
            '"nebula-contract-tests-shard-${_nebula_contract_shard}-of-4"',
            self.cmake_tests,
        )
        self.assertIn("--shard ${_nebula_contract_shard}/4", self.cmake_tests)
        self.assertIn("LABELS ${_nebula_contract_test_label}", self.cmake_tests)
        self.assertIn("RESOURCE_LOCK nebula-contract-suite", self.cmake_tests)
        self.assertIn("TIMEOUT 3000", self.cmake_tests)
        self.assertIn("--no-tests=error", self.cmake_tests)
        self.assertNotIn("NAME nebula-contract-tests\n", self.cmake_tests)

        workflows = self.release + self.contract
        self.assertEqual(
            4,
            workflows.count("-LE '^nebula-contract-suite$'"),
        )
        self.assertNotIn("-E '^nebula-contract-tests$'", workflows)

        contract_job = job_body(self.contract, "contract-tests")
        self.assertIn("timeout-minutes: 50", contract_job)
        self.assertIn("shard: [1, 2, 3, 4]", contract_job)
        self.assertEqual(
            2,
            contract_job.count("--shard ${{ matrix.shard }}/4"),
        )
        self.assertEqual(2, contract_job.count("--timeout 600"))

    def test_python_runner_and_unittest_entries_reject_warnings(self) -> None:
        self.assertEqual(
            self.cmake_tests.count("${Python3_EXECUTABLE} -W error"),
            9,
        )
        workflows = self.release + self.contract
        self.assertNotIn("python3 tests/run.py", workflows)
        self.assertEqual(workflows.count("python3 -W error tests/run.py"), 5)
        self.assertIn(
            '$probeArgs = @(\n              "-W", "error",\n'
            '              "tests/run.py",',
            self.contract,
        )

    def test_release_runs_native_tests_before_contract_and_packaging(self) -> None:
        body = job_body(self.release, "build-assets")
        unix_build = body.index("- name: Build\n")
        unix_ctest = body.index("- name: Run C++ Tests\n")
        unix_contract = body.index("- name: Run Contract Tests\n")
        unix_package = body.index("- name: Package Release Asset\n")
        self.assertLess(unix_build, unix_ctest)
        self.assertLess(unix_ctest, unix_contract)
        self.assertLess(unix_contract, unix_package)

        windows_build = body.index("- name: Build (MSYS2)\n")
        windows_ctest = body.index("- name: Run C++ Tests (MSYS2)\n")
        windows_contract = body.index("- name: Run Contract Tests (MSYS2)\n")
        windows_package = body.index("- name: Package Release Asset (MSYS2)\n")
        self.assertLess(windows_build, windows_ctest)
        self.assertLess(windows_ctest, windows_contract)
        self.assertLess(windows_contract, windows_package)
        self.assertEqual(body.count("--no-tests=error"), 2)

    def test_release_reproducibility_is_required_before_smoke(self) -> None:
        body = job_body(self.release, "build-assets")
        self.assertIn('SOURCE_DATE_EPOCH: "0"', body)
        unix_verify = body.index("- name: Verify Release Archive Reproducibility\n")
        unix_smoke = body.index("- name: Unix Release Smoke\n")
        windows_verify = body.index("- name: Verify Release Archive Reproducibility (MSYS2)\n")
        windows_smoke = body.index("- name: Windows Release Smoke\n")
        self.assertLess(unix_verify, unix_smoke)
        self.assertLess(windows_verify, windows_smoke)
        self.assertEqual(body.count("scripts/verify_release_reproducibility.py"), 2)

    def test_release_contract_results_are_preserved_per_platform(self) -> None:
        body = job_body(self.release, "build-assets")
        self.assertEqual(body.count("--text-out release-contract-tests.txt"), 2)
        self.assertEqual(body.count("--json-out release-contract-tests.json"), 2)
        self.assertEqual(body.count("--junit-out release-contract-tests.junit.xml"), 2)
        self.assertEqual(body.count("name: release-contract-reports-${{ matrix.target }}"), 1)
        self.assertEqual(body.count("if-no-files-found: error"), 1)
        self.assertIn("steps.contract_unix.outcome != 'skipped'", body)
        self.assertIn("steps.contract_msys2.outcome != 'skipped'", body)
        upload = body.index("- name: Upload Contract Test Reports\n")
        self.assertGreater(upload, body.index("- name: Run Contract Tests\n"))
        self.assertGreater(upload, body.index("- name: Run Contract Tests (MSYS2)\n"))

    def test_official_javascript_actions_target_node24_majors(self) -> None:
        workflows = self.release + self.contract
        expected = (
            "actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6",
            "actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1 # v6",
            "actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f # v6",
            "actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131 # v7",
        )
        for action in expected:
            self.assertIn(action, workflows)
        for retired_commit in (
            "34e114876b0b11c390a56381ad16ebd13914f8d5",
            "a26af69be951a213d495a4c3e4e4022e16d87065",
            "ea165f8d65b6e75b540449e92b4886f43607fa02",
            "d3f86a106a0bac45b974a628896c90dbdf5c8093",
        ):
            self.assertNotIn(retired_commit, workflows)


if __name__ == "__main__":
    unittest.main()
