from __future__ import annotations

import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from reproducible_archive import (
    archive_epoch,
    write_reproducible_tar_gz,
    write_reproducible_zip,
)

# Windows derives the execute bit from the executable suffix.
TOOL = "tool.exe" if os.name == "nt" else "tool"


class ReproducibleArchiveTests(unittest.TestCase):
    def test_zip_sorts_final_directory_names_alongside_prefixed_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            stage = parent / "bundle"
            (stage / "bin").mkdir(parents=True)
            (stage / "bin.txt").write_bytes(b"index")
            (stage / "bin" / "app").write_bytes(b"tool")
            output = parent / "out.zip"
            write_reproducible_zip(stage, output, 0)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(
                    archive.namelist(),
                    ["bundle/", "bundle/bin.txt", "bundle/bin/", "bundle/bin/app"],
                )

    def test_source_changes_abort_before_replacing_prior_archive(self) -> None:
        # A fresh interpreter scopes each audit hook to one real archive write.
        program = """
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from reproducible_archive import write_reproducible_tar_gz, write_reproducible_zip

root = Path(sys.argv[2]).resolve()
stage = root / "bundle"
stage.mkdir()
early = stage / "a.txt"
late = stage / "z.txt"
early.write_bytes(b"first")
late.write_bytes(b"second")
output = root / "release"
output.write_bytes(b"prior")
changed = False

def save_during_packaging(event, args):
    global changed
    if changed or event != "open" or args[0] != os.fspath(late):
        return
    changed = True
    if sys.argv[4] == "replace":
        replacement = root / "replacement"
        replacement.write_bytes(b"other")
        os.replace(replacement, early)
    elif sys.argv[4] == "grow":
        late.write_bytes(b"a larger file")
    else:
        (stage / "new.txt").write_bytes(b"new")

sys.addaudithook(save_during_packaging)
writer = write_reproducible_zip if sys.argv[3] == "zip" else write_reproducible_tar_gz
try:
    writer(stage, output, 0)
except ValueError as error:
    if "changed" not in str(error):
        raise
else:
    raise AssertionError(f"archive unexpectedly published during mutation test ({changed=})")
if not changed:
    raise AssertionError("source was never saved during packaging")
if output.read_bytes() != b"prior":
    raise AssertionError("previous archive was overwritten")
entries = os.listdir(root)
if sorted(entries) != sorted((stage.name, output.name)):
    raise AssertionError(f"unexpected directory entries after aborted write: {entries!r}")
"""
        for kind in ("tar", "zip"):
            for change in ("replace", "grow", "add"):
                with self.subTest(kind=kind, change=change), tempfile.TemporaryDirectory() as root:
                    result = subprocess.run(
                        [
                            sys.executable, "-B", "-W", "error", "-c", program,
                            str(REPO_ROOT / "scripts"), root, kind, change,
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)

    def _make_tree(self, parent: Path, reverse_order: bool, mtime: int) -> Path:
        root = parent / "bundle"
        root.mkdir(parents=True)
        paths = [root / "bin" / TOOL, root / "share" / "data.txt", root / "empty"]
        if reverse_order:
            paths.reverse()
        for path in paths:
            if path.suffix or path.name == TOOL:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("tool\n" if path.name == TOOL else "data\n", encoding="utf-8")
            else:
                path.mkdir(parents=True, exist_ok=True)
        (root / "bin" / TOOL).chmod(0o751)
        (root / "share" / "data.txt").chmod(0o640)
        for path in [*root.rglob("*"), root]:
            self.assertFalse(path.is_symlink())
            os.utime(path, (mtime, mtime))
        return root

    def test_tar_gz_is_byte_reproducible_and_metadata_is_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as raw_temp:
            temp = Path(raw_temp)
            first = self._make_tree(temp / "first", False, 1_000_000)
            second = self._make_tree(temp / "second", True, 2_000_000)
            first_archive = temp / "first.tar.gz"
            second_archive = temp / "second.tar.gz"

            write_reproducible_tar_gz(first, first_archive, 1234)
            write_reproducible_tar_gz(second, second_archive, 1234)

            self.assertEqual(first_archive.read_bytes(), second_archive.read_bytes())
            with tarfile.open(first_archive, "r:gz") as archive:
                members = archive.getmembers()
                self.assertEqual([member.name for member in members], sorted(member.name for member in members))
                for member in members:
                    self.assertEqual(member.mtime, 1234)
                    self.assertEqual(member.uid, 0)
                    self.assertEqual(member.gid, 0)
                    self.assertEqual(member.uname, "")
                    self.assertEqual(member.gname, "")
                    if member.isdir() or member.name.endswith("/bin/" + TOOL):
                        self.assertEqual(member.mode, 0o755)
                    else:
                        self.assertEqual(member.mode, 0o644)

    def test_zip_is_byte_reproducible_and_metadata_is_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as raw_temp:
            temp = Path(raw_temp)
            first = self._make_tree(temp / "first", False, 1_000_000)
            second = self._make_tree(temp / "second", True, 2_000_000)
            first_archive = temp / "first.zip"
            second_archive = temp / "second.zip"

            write_reproducible_zip(first, first_archive, 1234)
            write_reproducible_zip(second, second_archive, 1234)

            self.assertEqual(first_archive.read_bytes(), second_archive.read_bytes())
            with zipfile.ZipFile(first_archive) as archive:
                entries = archive.infolist()
                self.assertEqual([entry.filename for entry in entries], sorted(entry.filename for entry in entries))
                for entry in entries:
                    self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(entry.create_system, 3)
                    mode = stat.S_IMODE(entry.external_attr >> 16)
                    if entry.is_dir() or entry.filename.endswith("/bin/" + TOOL):
                        self.assertEqual(mode, 0o755)
                    else:
                        self.assertEqual(mode, 0o644)

    def test_content_change_changes_archive_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as raw_temp:
            temp = Path(raw_temp)
            root = self._make_tree(temp / "tree", False, 1_000_000)
            first_archive = temp / "first.tar.gz"
            second_archive = temp / "second.tar.gz"
            write_reproducible_tar_gz(root, first_archive, 0)
            (root / "share" / "data.txt").write_text("changed\n", encoding="utf-8")
            write_reproducible_tar_gz(root, second_archive, 0)
            self.assertNotEqual(first_archive.read_bytes(), second_archive.read_bytes())

    @unittest.skipIf(os.name == "nt", "symbolic link creation is not generally available on Windows")
    def test_symbolic_link_is_rejected_without_replacing_existing_output(self) -> None:
        with tempfile.TemporaryDirectory() as raw_temp:
            temp = Path(raw_temp)
            root = self._make_tree(temp / "tree", False, 1_000_000)
            (root / "outside-link").symlink_to(temp / "outside")
            output = temp / "release.tar.gz"
            output.write_bytes(b"existing")
            with self.assertRaisesRegex(ValueError, "symbolic link"):
                write_reproducible_tar_gz(root, output, 0)
            self.assertEqual(output.read_bytes(), b"existing")

    def test_source_date_epoch_policy_is_explicit_and_fail_closed(self) -> None:
        self.assertEqual(archive_epoch({}), 0)
        self.assertEqual(archive_epoch({"SOURCE_DATE_EPOCH": "1234"}), 1234)
        for raw in ("", "-1", "+1", "1.5", " 1", "4294967296"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                archive_epoch({"SOURCE_DATE_EPOCH": raw})


if __name__ == "__main__":
    unittest.main()
