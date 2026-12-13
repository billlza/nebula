from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from generate_release_manifest import _replace_pair
from release_lib import (
    RUNTIME_HEADER_PATHS,
    read_release_repository,
    read_repo_version,
    release_notes_name,
)
from release_signoff import _expected_release_files, _verify_formula, _verify_manifest


class RuntimeHeaderTests(unittest.TestCase):
    def test_signoff_covers_the_installed_runtime_headers(self) -> None:
        paths = sorted(
            f"include/{header.relative_to(ROOT).as_posix()}"
            for header in (ROOT / "runtime").rglob("*.hpp")
            if header.is_file()
        )
        self.assertTrue(paths)
        self.assertEqual(list(RUNTIME_HEADER_PATHS), paths)


class ReleaseManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.version = read_repo_version(ROOT)
        self.repo = read_release_repository(ROOT)
        self.checksums = self.root / "SHA256SUMS.txt"
        self.manifest = self.root / "release-manifest.json"
        self.formula = self.root / "nebula.rb"
        # This suite checks metadata against bytes. Archive contents and
        # attestation verification are exercised by the sign-off contract.
        for role, path in _expected_release_files(self.version).items():
            if role not in {"checksums", "manifest", "homebrew"}:
                (self.root / path).write_bytes(role.encode("utf-8"))
        self.command("render_homebrew_formula.py", "--output", self.formula, "--url-base", self.root.as_uri())
        self.command(
            "generate_release_manifest.py", "--checksums-out", self.checksums,
            "--manifest-out", self.manifest, "--base-url", self.root.as_uri(), "--require-all", "on",
        )
        self.original = self.manifest.read_bytes()
        self.data = json.loads(self.original)

    def command(self, script: str, *args: str | Path) -> None:
        subprocess.run(
            [sys.executable, "-W", "error", SCRIPTS / script, "--artifact-dir", self.root, *args],
            check=True, capture_output=True, timeout=30,
        )

    def failures(self) -> list[str]:
        checks = _verify_manifest(self.root, self.version, self.repo)
        self.assertTrue(checks)
        return [check.name for check in checks if not check.ok]

    def test_canonical_manifest_and_checksum_bytes(self) -> None:
        self.assertEqual(self.failures(), [])
        self.assertTrue(all(item.ok for item in _verify_formula(self.root, self.version)))
        self.assertNotIn(b"\r", self.original)
        self.assertNotIn(b"\r", self.checksums.read_bytes())
        record = self.data["metadata"]["manifest"]
        self.assertEqual(record["size"], len(self.original))
        digest = record["sha256"]
        record["sha256"] = ""
        encoded = (json.dumps(self.data, indent=2, ensure_ascii=True) + "\n").encode()
        self.assertEqual(digest, hashlib.sha256(encoded).hexdigest())

    def test_formula_pairs_each_url_with_its_digest(self) -> None:
        digests = [entry["sha256"] for entry in self.data["artifacts"][:2]]
        first, second = digests
        self.assertNotEqual(first, second)
        contents = self.formula.read_text(encoding="utf-8")
        self.assertIn(first, contents)
        self.assertIn(second, contents)
        swapped = contents.replace(first, "@slot@").replace(second, first).replace("@slot@", second)
        self.formula.write_text(swapped, encoding="utf-8")
        self.assertEqual(sum(not c.ok for c in _verify_formula(self.root, self.version)), 2)

    def test_missing_files_report_failures_without_a_traceback(self) -> None:
        self.checksums.unlink()
        (self.root / self.data["artifacts"][0]["name"]).unlink()
        result = subprocess.run(
            [sys.executable, "-W", "error", SCRIPTS / "release_signoff.py",
             "--artifact-dir", self.root, "--json-out", self.root / "result.json"],
            check=False, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        report = json.loads((self.root / "result.json").read_text(encoding="utf-8"))
        self.assertFalse(report["all_passed"])
        failures = {check["name"] for check in report["checks"] if not check["ok"]}
        self.assertIn("required-file:checksums", failures)
        self.assertIn("manifest:checksums-meta", failures)

    def test_wrong_manifest_shapes_fail_explicitly(self) -> None:
        for payload in (
            None, [], {"artifacts": None}, {"artifacts": [None]},
            {"backend_sdks": [42]}, {"sboms": [False]}, {"metadata": None},
            {"metadata": {"manifest": 42}}, {"metadata": {"checksums": []}},
        ):
            with self.subTest(payload=payload):
                self.manifest.write_bytes(json.dumps(payload).encode())
                self.assertTrue(self.failures())

    def test_bad_sections_in_a_complete_manifest(self) -> None:
        for name, value in (("artifacts", {}), ("attestations", [1]), ("backend_sdks", [{}]),
                            ("sboms", [{"name": []}])):
            with self.subTest(name=name):
                payload = json.loads(self.original)
                payload[name] = value
                self.manifest.write_bytes(json.dumps(payload).encode())
                self.assertIn("manifest:" + name.replace("_", "-"), self.failures())

    def test_duplicate_json_fields_are_not_silently_replaced(self) -> None:
        self.manifest.write_bytes(b'{"version": "extra", ' + self.original[1:])
        self.assertIn("release-manifest", self.failures())

    def test_invalid_destination_preserves_existing_outputs(self) -> None:
        sentinel = b"last complete checksums"
        self.checksums.write_bytes(sentinel)
        alias = self.root / "alias"
        alias.hardlink_to(self.checksums)
        formula = self.formula.read_bytes()
        for output in (self.checksums, self.root / "missing" / "manifest.json", alias, self.formula, self.root):
            with self.subTest(output=output):
                result = subprocess.run(
                    [sys.executable, "-W", "error", SCRIPTS / "generate_release_manifest.py",
                     "--artifact-dir", self.root, "--checksums-out", self.checksums,
                     "--manifest-out", output, "--require-all", "on"],
                    check=False, capture_output=True, text=True, timeout=30,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.checksums.read_bytes(), sentinel)
                self.assertEqual(self.manifest.read_bytes(), self.original)
                self.assertEqual(self.formula.read_bytes(), formula)

    def test_failed_second_rename_rolls_back_first_rename(self) -> None:
        staged = self.root / "stage"
        staged.mkdir()
        original = self.checksums.read_bytes()
        for existing in (True, False):
            with self.subTest(existing=existing):
                if not existing:
                    self.checksums.unlink()
                new_sums = staged / "sums"
                new_sums.write_bytes(b"new checksums")
                with self.assertRaises(FileNotFoundError):
                    _replace_pair(new_sums, self.checksums, staged / "missing", self.manifest)
                self.assertFalse(new_sums.exists())
                self.assertEqual(self.checksums.exists(), existing)
                if existing:
                    self.assertEqual(self.checksums.read_bytes(), original)
                self.assertEqual(self.manifest.read_bytes(), self.original)

    def test_duplicate_items_are_rejected_by_their_section(self) -> None:
        for section in ("artifacts", "backend_sdks", "sboms", "attestations"):
            with self.subTest(section=section):
                data = json.loads(self.original)
                data[section].append(data[section][0])
                self.manifest.write_bytes(json.dumps(data).encode())
                self.assertIn("manifest:" + section.replace("_", "-"), self.failures())

    def test_notes_and_formula_are_checked_against_the_bundle(self) -> None:
        for path in (self.formula, self.root / release_notes_name(self.version)):
            with self.subTest(name=path.name):
                path.write_bytes(path.read_bytes() + b"changed")
                self.assertIn("manifest:sha256:" + path.name, self.failures())

    def test_checksums_match_files_once_each(self) -> None:
        raw = self.checksums.read_bytes()
        first = raw.splitlines(keepends=True)[0]
        for content in (raw + first, raw[len(first):], b"bad\n", raw.replace(first[:1], b"X", 1)):
            with self.subTest(length=len(content)):
                self.checksums.write_bytes(content)
                self.assertIn("manifest:checksums-content", self.failures())

    def test_target_and_sbom_subject_are_bound_to_file_names(self) -> None:
        data = self.data
        data["artifacts"][0]["target"] = data["artifacts"][1]["target"]
        data["sboms"][0]["subject"] = data["sboms"][1]["subject"]
        self.manifest.write_bytes(json.dumps(data).encode())
        failures = self.failures()
        self.assertIn("manifest:artifacts", failures)
        self.assertIn("manifest:sboms", failures)
