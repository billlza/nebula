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

    def test_contract_runs_cancel_superseded_checks_per_ref(self) -> None:
        self.assertIn(
            "\nconcurrency:\n"
            "  group: ${{ github.workflow }}-${{ github.ref }}\n"
            "  cancel-in-progress: true\n",
            self.contract,
        )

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

    def test_gap_dependencies_are_hash_checked_for_both_python_ranges(self) -> None:
        locked = (
            "pip install --require-hashes -r "
            "tests/universe_os_gap_analysis/requirements.txt"
        )
        for workflow in (self.release, self.contract):
            body = job_body(workflow, "universe-os-gap-analysis")
            self.assertIn(f"python3 -m {locked}", body)

        backend = job_body(self.contract, "linux-backend-ga-hardening")
        minimum = backend.index('python-version: "3.11"')
        verify = backend.index("bash scripts/test_minimum_python.sh")
        self.assertLess(minimum, verify)
        self.assertLess(verify, backend.index("with: *ci-python"))

        script = (REPO_ROOT / "scripts" / "test_minimum_python.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("set -euo pipefail", script)
        registry = script.index("python3 -W error -m unittest discover -s tests/registry")
        self.assertLess(registry, script.index('python3 -m venv "$venv"'))
        self.assertIn(f'"$venv/bin/python" -m {locked}', script)
        self.assertIn('"$venv/bin/python" -m pip check', script)
        self.assertIn('"$venv/bin/python" -W error -m unittest', script)
        self.assertIn("test_final_validation.CommittedArtifactSetTests", script)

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
        target = self.cmake_tests.split("add_custom_target(nebula-contract-tests", 1)[1]
        command = target.split("\n)", 1)[0]
        self.assertIn('-L "^${_nebula_contract_test_label}$"', command)
        self.assertIn("VERBATIM", command)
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
        self.assertEqual(
            2,
            contract_job.count("--shard ${{ matrix.shard }}/${{ matrix.shard_count }}"),
        )
        self.assertEqual(2, contract_job.count("--timeout 600"))
        self.assertEqual(2, contract_job.count("--balance-shards"))
        self.assertEqual(2, contract_job.count("--balance-shards --progress"))

    def test_hosted_contract_shards_cover_each_platform_exactly_once(self) -> None:
        job = job_body(self.contract, "contract-tests")
        self.assertIn("fail-fast: false", job)
        self.assertIn("os: [ubuntu-latest, macos-15-intel, macos-15, windows-2022]", job)
        self.assertIn("shard: [1, 2, 3, 4, 5, 6, 7]", job)
        totals = {"ubuntu-latest": 4, "macos-15-intel": 7, "macos-15": 4, "windows-2022": 4}
        matrix = job.split("      matrix:\n", 1)[1].split("\n    runs-on:", 1)[0]
        exclusions, platforms = matrix.split("        exclude:\n", 1)[1].split("        include:\n", 1)
        self.assertCountEqual(
            [line.strip() for line in exclusions.splitlines() if line.strip()],
            [
                f"- {{os: {runner}, shard: {index}}}"
                for runner, count in totals.items()
                for index in range(count + 1, 8)
            ],
        )
        self.assertCountEqual(
            re.findall(r"^          - \{os: ([\w-]+), shard_count: (\d+), ", platforms, re.MULTILINE),
            [(runner, str(count)) for runner, count in totals.items()],
        )
        self.assertEqual(platforms.count("          - "), len(totals))
        for shell in ("unix", "msys2"):
            self.assertEqual(job.count(f"if: matrix.shell_kind == '{shell}' && matrix.shard == 1"), 1)
        reports = job.split("      - name: Upload Reports\n", 1)[1]
        self.assertIn("if: always()", reports)
        self.assertIn("if-no-files-found: error", reports)
        self.assertIn("name: contract-test-reports-${{ matrix.target }}-shard${{ matrix.shard }}", reports)
        for item in ("contract-tests.txt", "contract-tests.json", "contract-tests.junit.xml"):
            self.assertIn(f"            {item}\n", reports)

    def test_only_ctest_shards_build_the_extra_native_targets(self) -> None:
        job = job_body(self.contract, "contract-tests")
        unix = job.split("- name: Build\n", 1)[1].split("- name: Run C++ Tests\n", 1)[0]
        windows = job.split("- name: Build (MSYS2)\n", 1)[1].split(
            "- name: Run C++ Tests (MSYS2)\n", 1
        )[0]
        target = "${{ matrix.shard == 1 && 'all' || 'nebula' }}"
        self.assertIn(
            f"run: &build-contract-targets cmake --build build --target {target} -j\n",
            unix,
        )
        self.assertIn("run: *build-contract-targets\n", windows)
        self.assertIn("add_dependencies(nebula nebula-protocol-abi-validator)", self.cmake)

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

    def test_release_and_contract_matrices_use_strict_optimized_binaries(self) -> None:
        for text, job in ((self.contract, "contract-tests"), (self.release, "build-assets")):
            commands = [
                line for line in job_body(text, job).splitlines()
                if "run: cmake -S . -B build " in line
            ]
            self.assertEqual(len(commands), 2)
            for command in commands:
                for flag in ("NEBULA_STRICT=ON", "NEBULA_WERROR=ON", "CMAKE_BUILD_TYPE=Release"):
                    self.assertIn("-D" + flag, command.split())
        asan = job_body(self.contract, "asan-ubsan-test-harness")
        self.assertNotIn("continue-on-error", asan)
        self.assertIn("-DCMAKE_BUILD_TYPE=Debug", asan)
        self.assertIn("bash scripts/test_sanitized_compiler.sh build-sanitize", asan)

    def test_postgres_contracts_require_a_live_private_cluster(self) -> None:
        body = job_body(self.contract, "postgres-contracts")
        self.assertNotIn("continue-on-error", body)
        self.assertNotIn("secrets.", body)
        self.assertIn("-DNEBULA_STRICT=ON -DNEBULA_WERROR=ON -DCMAKE_BUILD_TYPE=Release", body)
        self.assertIn("python3 -W error scripts/test_postgres_contracts.py", body)
        self.assertIn('--pg-bin "$(pg_config --bindir)"', body)
        script = (REPO_ROOT / "scripts/test_postgres_contracts.py").read_text(encoding="utf-8")
        self.assertIn('"--fail-on-skip"', script)
        self.assertIn('"--auth-host=reject"', script)
        self.assertIn('"--auth-local=peer"', script)
        self.assertIn("listen_addresses=''", script)

    def test_compiler_and_service_regressions_propagate_failures(self) -> None:
        for name in ("compiler-crash-diagnostic", "contract-failure-diagnostic"):
            body = job_body(self.contract, name)
            self.assertNotIn("continue-on-error", body)
            self.assertIn("-DNEBULA_STRICT=ON -DNEBULA_WERROR=ON", body)
        scripts = REPO_ROOT / "scripts"
        check = "bash scripts/test_compiler_crash_inputs.sh"
        self.assertIn(check, job_body(self.contract, "compiler-crash-diagnostic"))
        self.assertIn(check, (scripts / "test_sanitized_compiler.sh").read_text(encoding="utf-8"))
        cases = (scripts / "contract_failure_diagnostic.sh").read_text(encoding="utf-8")
        self.assertIn("python3 -W error tests/run.py", cases)
        self.assertIn("--fail-on-skip", cases)
        self.assertIn("--json-out", cases)
        self.assertNotIn("--keep-temp", cases)
        self.assertNotIn("--run-gate none", cases)

    def test_checkouts_do_not_retain_git_credentials(self) -> None:
        for workflow in (self.release, self.contract):
            checkouts = workflow.split("uses: actions/checkout@")[1:]
            self.assertTrue(checkouts)
            for step in checkouts:
                self.assertIn("persist-credentials: false", step.split("\n      - ", 1)[0])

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

    def test_windows_shell_contract_tools_are_explicit(self) -> None:
        for workflow in (self.release, self.contract):
            with self.subTest(release=workflow == self.release):
                setup = workflow.split("- name: Setup MSYS2\n", 1)[1].split("- name:", 1)[0]
                packages = setup.split("install: >-", 1)[1].split()
                self.assertIn("git", packages)
                self.assertIn("diffutils", packages)
                step = workflow.split("- name: Run Contract Tests (MSYS2)", 1)[1].split("- name:", 1)[0]
                self.assertIn('with_windows_sqlite.py --compiler "${{ matrix.binary }}"', step)

    def test_windows_contract_shards_have_one_package_cache_writer(self) -> None:
        job = job_body(self.contract, "contract-tests")
        setup = job.split("- name: Setup MSYS2\n", 1)[1].split("- name:", 1)[0]
        self.assertIn("if: matrix.shell_kind == 'msys2'\n", setup)
        self.assertIn("update: true\n", setup)
        self.assertEqual(
            re.findall(r"^          cache: (.+)$", setup, re.MULTILINE),
            ["${{ matrix.shard == 1 }}"],
        )

    def test_windows_contract_cache_uses_a_stable_private_install_root(self) -> None:
        def locations(workflow: str) -> list[str]:
            setup = workflow.split("- name: Setup MSYS2\n", 1)[1].split("- name:", 1)[0]
            return re.findall(r"^          location: (.+)$", setup, re.MULTILINE)

        root = r"${{ runner.temp }}\contract"
        self.assertEqual(locations(self.contract), [root])
        self.assertNotIn(root, locations(self.release))

    def test_sqlite_is_scoped_to_the_windows_contract_steps(self) -> None:
        for workflow in (self.release, self.contract):
            with self.subTest(release=workflow == self.release):
                prepare = "python3 -W error scripts/with_windows_sqlite.py"
                self.assertEqual(workflow.count(prepare), 1)
                step = workflow.split("- name: Run Contract Tests (MSYS2)", 1)[1].split("- name:", 1)[0]
                self.assertIn("if: matrix.shell_kind == 'msys2'", step)
                self.assertLess(step.index(prepare), step.index("tests/run.py"))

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

    def test_all_workflow_actions_use_reviewed_release_commits(self) -> None:
        workflows = self.release + self.contract
        expected = {
            "actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6 # v4.2.2",
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
            "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8.0.2",
            "actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce # v7.2.0",
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0",
            "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2",
            "msys2/setup-msys2@44f5200f40cc9c28b5d3fdc83540783f92d61f5e # v2.35.0",
            "softprops/action-gh-release@b8fc24e13ab96efed5a0dd7ec0e96411a26065e3 # v3.1.0",
        }
        used = set(re.findall(r"^\s*(?:- )?uses:\s*(.+)$", workflows, re.MULTILINE))
        self.assertEqual(used, expected)
        for retired_commit in (
            "76df9a0d4636bcedaa4271df5a97749b18adabf5",
            "34e114876b0b11c390a56381ad16ebd13914f8d5",
            "a26af69be951a213d495a4c3e4e4022e16d87065",
            "ea165f8d65b6e75b540449e92b4886f43607fa02",
            "d3f86a106a0bac45b974a628896c90dbdf5c8093",
        ):
            self.assertNotIn(retired_commit, workflows)


if __name__ == "__main__":
    unittest.main()
