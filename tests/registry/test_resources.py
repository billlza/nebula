from __future__ import annotations

import io
import os
import sys
import tarfile
import tempfile
import unittest
from email.message import Message
from pathlib import Path


REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

from registry_archive import (
    ArchiveLimits,
    extract_package_archive,
    snapshot_tree,
    write_package_archive,
)
from registry_contract import (
    PackageIdentity,
    RegistryContractError,
    validate_package_root,
)
from registry_resources import (
    RegistryArchiveError,
    RegistryLimitError,
    RegistryResourceError,
    parse_content_length,
    read_bounded,
)


def write_package(root: Path, identity: PackageIdentity, value: str = "one") -> None:
    (root / "src").mkdir(parents=True)
    (root / "src" / "lib.nb").write_text(f"module lib\n// {value}\n", encoding="utf-8")
    (root / "nebula.toml").write_text(
        "schema_version = 1\n"
        "[package]\n"
        f'name = "{identity.name}"\n'
        f'version = "{identity.version}"\n'
        'entry = "src/lib.nb"\n'
        'src_dir = "src"\n',
        encoding="utf-8",
    )
    (root / "nebula-package.toml").write_text(
        "schema_version = 1\n"
        f'name = "{identity.name}"\n'
        f'version = "{identity.version}"\n'
        'source_kind = "registry"\n'
        f'source_hint = "{identity.source_hint}"\n',
        encoding="utf-8",
    )


class BoundedResourceTests(unittest.TestCase):
    def test_bounded_read_and_content_length_are_strict(self) -> None:
        with self.assertRaises(RegistryLimitError):
            read_bounded(io.BytesIO(b"12345"), maximum=4)
        with self.assertRaises(RegistryResourceError):
            read_bounded(io.BytesIO(b"123"), maximum=4, expected_length=4)

        headers = Message()
        headers.add_header("Content-Length", "4")
        self.assertEqual(parse_content_length(headers, maximum=4), 4)
        headers.add_header("Content-Length", "4")
        with self.assertRaises(RegistryResourceError):
            parse_content_length(headers, maximum=4)

        for raw in ("-1", "+1", "1.0", "nan"):
            invalid = Message()
            invalid.add_header("Content-Length", raw)
            with self.subTest(raw=raw), self.assertRaises(RegistryResourceError):
                parse_content_length(invalid)

    def test_archive_round_trip_is_bounded_and_identity_bound(self) -> None:
        identity = PackageIdentity("roundtrip_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "package"
            write_package(package, identity)
            archive_path = root / "package.tar.gz"
            with archive_path.open("wb") as output:
                write_package_archive(package, output)
            second_archive = root / "package-2.tar.gz"
            with second_archive.open("wb") as output:
                write_package_archive(package, output)
            self.assertEqual(archive_path.read_bytes(), second_archive.read_bytes())
            extracted = root / "extracted"
            extracted.mkdir()
            with archive_path.open("rb") as source:
                extract_package_archive(source, extracted)
            validate_package_root(extracted, identity)
            self.assertEqual(snapshot_tree(package), snapshot_tree(extracted))
            if os.name != "nt":
                self.assertEqual((extracted / "src" / "lib.nb").stat().st_mode & 0o777, 0o600)

    def test_manifest_and_metadata_must_match_requested_identity(self) -> None:
        identity = PackageIdentity("bound_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "package"
            write_package(package, identity)
            (package / "nebula-package.toml").write_text(
                'schema_version = 1\nname = "other_pkg"\nversion = "1.0.0"\n'
                'source_kind = "registry"\nsource_hint = "other_pkg@1.0.0"\n',
                encoding="utf-8",
            )
            with self.assertRaises(RegistryContractError):
                validate_package_root(package, identity)

    def test_archive_rejects_links_duplicates_and_expansion_limits(self) -> None:
        cases: list[tuple[str, bytes, type[Exception], ArchiveLimits]] = []

        link_buffer = io.BytesIO()
        with tarfile.open(fileobj=link_buffer, mode="w:gz") as archive:
            link = tarfile.TarInfo("linked")
            link.type = tarfile.SYMTYPE
            link.linkname = "target"
            archive.addfile(link)
        cases.append(("link", link_buffer.getvalue(), RegistryArchiveError, ArchiveLimits()))

        duplicate_buffer = io.BytesIO()
        with tarfile.open(fileobj=duplicate_buffer, mode="w:gz") as archive:
            for data in (b"a", b"b"):
                info = tarfile.TarInfo("same.txt")
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        cases.append(("duplicate", duplicate_buffer.getvalue(), RegistryArchiveError, ArchiveLimits()))

        large_buffer = io.BytesIO()
        with tarfile.open(fileobj=large_buffer, mode="w:gz") as archive:
            info = tarfile.TarInfo("large.txt")
            info.size = 4
            archive.addfile(info, io.BytesIO(b"1234"))
        cases.append(
            (
                "expanded-limit",
                large_buffer.getvalue(),
                RegistryLimitError,
                ArchiveLimits(max_file_bytes=3, max_total_bytes=3),
            )
        )

        for name, payload, expected_error, limits in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "extract"
                root.mkdir()
                with self.assertRaises(expected_error):
                    extract_package_archive(io.BytesIO(payload), root, limits)

    def test_unsafe_member_does_not_change_outside_sentinel(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sentinel = root / "sentinel.txt"
            sentinel.write_text("unchanged", encoding="utf-8")
            extract_root = root / "extract"
            extract_root.mkdir()
            archive_buffer = io.BytesIO()
            with tarfile.open(fileobj=archive_buffer, mode="w:gz") as archive:
                data = b"changed"
                info = tarfile.TarInfo("../sentinel.txt")
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            archive_buffer.seek(0)
            with self.assertRaises(RegistryArchiveError):
                extract_package_archive(archive_buffer, extract_root)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")


if __name__ == "__main__":
    unittest.main()
