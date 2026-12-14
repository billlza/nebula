from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.lib import freestanding_toolchain_fixture as fixture
from tests.lib import freestanding_toolchain_policy as policy
from tests.lib import nebula_invoker

TESTS_ROOT = Path(__file__).resolve().parents[1]


def _tagged_case() -> dict[str, object]:
    return {"tags": [fixture.FREESTANDING_TOOLCHAIN_TAG]}


def _write_fake_compiler(path: Path) -> None:
    path.write_text(
        """#!/bin/sh
if [ "$#" -eq 1 ] && [ "$1" = "--version" ]; then
  printf '%s\n' 'fixture clang 1.0'
  exit 0
fi
for argument in "$@"; do
  if [ "$argument" = "-dumpmachine" ]; then
    printf '%s\n' 'x86_64-unknown-none'
    exit 0
  fi
  if [ "$argument" = "-fsyntax-only" ]; then
    exit 0
  fi
done
exit 64
""",
        encoding="utf-8",
    )
    path.chmod(0o700)


def _write_fake_binary(path: Path) -> None:
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o700)


def _run_resolver(root: Path, *, probe_capabilities: bool) -> subprocess.CompletedProcess[str]:
    command = [
        "/bin/sh",
        str(TESTS_ROOT / "lib" / "resolve_freestanding_toolchain_root.sh"),
    ]
    if probe_capabilities:
        command.append("--probe-capabilities")
    environment = os.environ.copy()
    environment["NEBULA_FREESTANDING_TOOLCHAIN_ROOT"] = str(root)
    environment["NEBULA_TEST_PYTHON"] = sys.executable
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        env=environment,
        text=True,
        timeout=10,
    )


@unittest.skipIf(os.name == "nt", "POSIX toolchain fixture is not used on Windows")
class FreestandingToolchainFixtureTests(unittest.TestCase):
    def test_untagged_selection_does_not_discover_or_copy_a_compiler(self) -> None:
        with (
            mock.patch.object(fixture, "_discover_compiler") as discover,
            fixture.prepared_freestanding_toolchain(
                [{"tags": []}], TESTS_ROOT, Path(sys.executable)
            ) as root,
        ):
            self.assertIsNone(root)
        discover.assert_not_called()

    def test_darwin_selection_distinguishes_xcode_and_standalone_tools(self) -> None:
        developer = Path("/Applications/Xcode Beta.app/Contents/Developer")
        self.assertEqual(
            developer / "Toolchains" / "XcodeDefault.xctoolchain" / "usr",
            fixture._darwin_toolchain_root(str(developer)),
        )
        standalone = Path("/Library/Developer/CommandLineTools")
        self.assertEqual(
            standalone / "usr",
            fixture._darwin_toolchain_root(f"{standalone}/"),
        )

    def test_darwin_selection_requires_one_absolute_directory(self) -> None:
        for selected in ("", "relative/Developer", "/a\n/b", "/a\r/b", "/a\0b"):
            with self.subTest(selected=selected), self.assertRaises(
                fixture.FreestandingToolchainFixtureError
            ):
                fixture._darwin_toolchain_root(selected)

    def test_missing_xcode_toolchain_does_not_select_developer_bin(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-developer-") as temp_dir:
            developer = Path(temp_dir) / "Contents" / "Developer"
            (developer / "usr" / "bin").mkdir(parents=True)
            _write_fake_compiler(developer / "usr" / "bin" / "clang++")
            root = fixture._darwin_toolchain_root(str(developer))
            with self.assertRaisesRegex(
                policy.FreestandingToolchainFixtureError,
                "could not canonicalize freestanding toolchain root",
            ):
                policy.resolve_toolchain_compiler(root)

    def test_automatic_fixture_is_private_probed_and_removed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-source-") as temp_dir:
            source = Path(temp_dir) / "clang++"
            _write_fake_compiler(source)
            binary = Path(temp_dir) / "nebula"
            _write_fake_binary(binary)

            prepared_root: Path | None = None
            with (
                mock.patch.object(fixture, "_discover_compiler", return_value=source),
                fixture.prepared_freestanding_toolchain(
                    [_tagged_case()], TESTS_ROOT, binary
                ) as prepared,
            ):
                self.assertIsNotNone(prepared)
                assert prepared is not None
                prepared_root = prepared.toolchain_root.parent
                private_compiler = prepared.toolchain_root / "bin" / "clang++"
                self.assertEqual(source.read_bytes(), private_compiler.read_bytes())
                self.assertEqual(binary.read_bytes(), prepared.binary.read_bytes())
                for path in (
                    prepared_root,
                    prepared.toolchain_root,
                    private_compiler.parent,
                    private_compiler,
                    prepared.binary,
                ):
                    self.assertEqual(0o700, stat.S_IMODE(path.stat().st_mode), str(path))

            assert prepared_root is not None
            self.assertFalse(prepared_root.exists())

    def test_explicit_fixture_is_validated_without_mutation_or_cleanup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-explicit-") as temp_dir:
            root = Path(temp_dir) / "toolchain"
            root.mkdir(mode=0o700)
            (root / "bin").mkdir(mode=0o700)
            compiler = root / "bin" / "clang++"
            _write_fake_compiler(compiler)
            before = compiler.read_bytes()
            binary = Path(temp_dir) / "nebula"
            _write_fake_binary(binary)

            with (
                mock.patch.dict(os.environ, {"NEBULA_FREESTANDING_TOOLCHAIN_ROOT": str(root)}),
                fixture.prepared_freestanding_toolchain(
                    [_tagged_case()], TESTS_ROOT, binary
                ) as prepared,
            ):
                self.assertIsNotNone(prepared)
                assert prepared is not None
                self.assertEqual(root.resolve(), prepared.toolchain_root)
                self.assertNotEqual(binary.resolve(), prepared.binary)
                self.assertEqual(binary.read_bytes(), prepared.binary.read_bytes())

            self.assertTrue(root.exists())
            self.assertEqual(before, compiler.read_bytes())

    def test_group_writable_compiler_is_rejected_before_probe(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-untrusted-") as temp_dir:
            compiler = Path(temp_dir) / "clang++"
            _write_fake_compiler(compiler)
            compiler.chmod(0o770)

            with self.assertRaisesRegex(
                fixture.FreestandingToolchainFixtureError,
                "must not be group/world writable",
            ):
                policy.validate_trusted_compiler(compiler)

    def test_fifo_compiler_is_rejected_without_blocking(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-fifo-input-") as temp_dir:
            compiler = Path(temp_dir) / "clang++"
            os.mkfifo(compiler, mode=0o700)
            started = time.monotonic()

            with self.assertRaisesRegex(
                fixture.FreestandingToolchainFixtureError,
                "must be a regular file",
            ):
                policy.validate_trusted_compiler(compiler)

            self.assertLess(time.monotonic() - started, 1.0)

    def test_symlink_to_group_writable_compiler_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-symlink-") as temp_dir:
            root = Path(temp_dir)
            target = root / "clang-real"
            _write_fake_compiler(target)
            target.chmod(0o707)
            link = root / "clang++"
            link.symlink_to(target)

            with self.assertRaisesRegex(
                fixture.FreestandingToolchainFixtureError,
                "must not be group/world writable",
            ):
                policy.validate_trusted_compiler(link)

    def test_resolver_preflight_rejects_group_writable_compiler(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-resolver-") as temp_dir:
            root = Path(temp_dir) / "toolchain"
            root.mkdir(mode=0o700)
            (root / "bin").mkdir(mode=0o700)
            compiler = root / "bin" / "clang++"
            _write_fake_compiler(compiler)
            compiler.chmod(0o770)
            result = _run_resolver(root, probe_capabilities=False)

        self.assertEqual(1, result.returncode)
        self.assertIn("must not be group/world writable", result.stderr)

    def test_resolver_rejects_unsafe_logical_bin_before_copy_or_execution(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-logical-bin-") as temp_dir:
            base = Path(temp_dir)
            root = base / "toolchain"
            bin_directory = root / "bin"
            root.mkdir(mode=0o700)
            bin_directory.mkdir(mode=0o700)
            trusted_directory = base / "trusted"
            trusted_directory.mkdir(mode=0o700)
            marker = base / "executed"
            target = trusted_directory / "clang-real"
            target.write_text(
                f"#!{sys.executable}\n"
                "from pathlib import Path\n"
                "import sys\n"
                f"Path({str(marker)!r}).touch()\n"
                "print('fixture clang 1.0' if '--version' in sys.argv else "
                "'x86_64-unknown-none')\n",
                encoding="utf-8",
            )
            target.chmod(0o700)
            (bin_directory / "clang++").symlink_to(target)
            bin_directory.chmod(0o777)

            result = _run_resolver(root, probe_capabilities=True)

            self.assertEqual(1, result.returncode)
            self.assertIn("non-sticky and world-writable", result.stderr)
            self.assertFalse(marker.exists())
            self.assertEqual([], list(bin_directory.glob(".nebula-toolchain-probe.*")))

    def test_resolver_rejects_compiler_that_resolves_outside_root(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-escape-") as temp_dir:
            base = Path(temp_dir)
            root = base / "toolchain"
            root.mkdir(mode=0o700)
            (root / "bin").mkdir(mode=0o700)
            target = base / "clang-real"
            _write_fake_compiler(target)
            (root / "bin" / "clang++").symlink_to(target)

            result = _run_resolver(root, probe_capabilities=False)

        self.assertEqual(1, result.returncode)
        self.assertIn("resolves outside its toolchain root", result.stderr)

    def test_capability_probe_rejects_excessive_compiler_output(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-output-") as temp_dir:
            root = Path(temp_dir) / "toolchain"
            root.mkdir(mode=0o700)
            (root / "bin").mkdir(mode=0o700)
            compiler = root / "bin" / "clang++"
            compiler.write_text(
                f"#!{sys.executable}\n"
                "import sys\n"
                "if '--version' in sys.argv:\n"
                "    sys.stdout.write('x' * 131072)\n"
                "elif '-dumpmachine' in sys.argv:\n"
                "    print('x86_64-unknown-none')\n",
                encoding="utf-8",
            )
            compiler.chmod(0o700)

            result = _run_resolver(root, probe_capabilities=True)

            self.assertEqual(1, result.returncode)
            self.assertIn("exceeded the 65536-byte output limit", result.stderr)
            self.assertEqual([], list((root / "bin").glob(".nebula-toolchain-probe.*")))

    def test_external_probe_cannot_leave_a_descendant(self) -> None:
        environment = {"LANG": "C", "LC_ALL": "C", "PATH": "/usr/bin:/bin", "TZ": "UTC"}
        if os.geteuid() == 0:
            with self.assertRaisesRegex(
                fixture.FreestandingToolchainFixtureError,
                "cannot enforce its no-descendant boundary as root",
            ):
                policy.bounded_command_output(
                    [sys.executable, "-c", "pass"],
                    "root probe",
                    environment,
                    forbid_descendants=True,
                )
            return

        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-descendant-") as temp_dir:
            pid_file = Path(temp_dir) / "spawned.pid"
            program = (
                "import pathlib,subprocess,sys;"
                "p=pathlib.Path(sys.argv[1]);"
                "\ntry: c=subprocess.Popen(['/bin/sleep','30'])"
                "\nexcept OSError: print('spawn-blocked'); raise SystemExit(0)"
                "\np.write_text(str(c.pid),encoding='ascii')"
            )
            started = time.monotonic()
            output = policy.bounded_command_output(
                [sys.executable, "-I", "-S", "-c", program, str(pid_file)],
                "descendant denial probe",
                environment,
                forbid_descendants=True,
            )

            self.assertLess(time.monotonic() - started, 2.0)
            self.assertIn("spawn-blocked", output)
            self.assertFalse(pid_file.exists())

    @unittest.skipIf(
        os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
        "no-descendant probe fails closed as root",
    )
    def test_probe_requires_real_integrated_frontend_execution(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-plan-only-") as temp_dir:
            compiler = Path(temp_dir) / "clang++"
            compiler.write_text(
                """#!/bin/sh
if [ "$#" -eq 1 ] && [ "$1" = "--version" ]; then
  printf '%s\n' 'fixture clang 1.0'
  exit 0
fi
for argument in "$@"; do
  if [ "$argument" = "-dumpmachine" ]; then
    printf '%s\n' 'x86_64-unknown-none'
    exit 0
  fi
  if [ "$argument" = "-###" ]; then
    exit 0
  fi
done
exit 99
""",
                encoding="utf-8",
            )
            compiler.chmod(0o700)

            with self.assertRaisesRegex(
                fixture.FreestandingToolchainFixtureError,
                "frontend execution probe exited with status 99",
            ):
                policy.probe_compiler(compiler)

    @unittest.skipUnless(sys.platform == "darwin", "macOS quarantine policy")
    def test_quarantined_compiler_is_rejected_before_execution(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-toolchain-quarantine-") as temp_dir:
            compiler = Path(temp_dir) / "clang++"
            _write_fake_compiler(compiler)
            subprocess.run(
                [
                    "/usr/bin/xattr",
                    "-w",
                    "com.apple.quarantine",
                    "0081;00000000;NebulaToolchainTest;",
                    str(compiler),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )

            with self.assertRaisesRegex(
                fixture.FreestandingToolchainFixtureError,
                "quarantined and must not be probed",
            ):
                policy.validate_trusted_compiler(compiler)

    def test_outer_toolchain_environment_is_removed_before_case_overrides(self) -> None:
        with mock.patch.dict(
            os.environ,
            {"NEBULA_FREESTANDING_TOOLCHAIN_ROOT": "/outer/unvalidated"},
        ):
            untagged = nebula_invoker._execution_environment(
                None,
                ("NEBULA_FREESTANDING_TOOLCHAIN_ROOT",),
            )
            tagged = nebula_invoker._execution_environment(
                {"NEBULA_FREESTANDING_TOOLCHAIN_ROOT": "/private/validated"},
                ("NEBULA_FREESTANDING_TOOLCHAIN_ROOT",),
            )

        self.assertNotIn("NEBULA_FREESTANDING_TOOLCHAIN_ROOT", untagged)
        self.assertEqual(
            "/private/validated",
            tagged["NEBULA_FREESTANDING_TOOLCHAIN_ROOT"],
        )


if __name__ == "__main__":
    unittest.main()
