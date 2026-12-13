from __future__ import annotations

import io
import os
import socket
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
    IO_CHUNK_BYTES,
    RegistryArchiveError,
    RegistryLimitError,
    RegistryResourceError,
    copy_bounded,
    optional_content_length,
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


class FragmentedBuffer(io.BytesIO):
    """A finite sink accepting at most one fragment per write."""

    def __init__(self, capacity: int, fragment: int):
        super().__init__()
        self.capacity = capacity
        self.fragment = fragment

    def write(self, data: bytes | memoryview) -> int:
        count = min(self.capacity - self.tell(), self.fragment)
        return super().write(data[:count])


class BoundedResourceTests(unittest.TestCase):
    def test_implicit_archive_directories_use_the_tree_budget_before_creation(self) -> None:
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w:gz") as archive:
            item = tarfile.TarInfo("src/lib/value.nb")
            item.size = 3
            archive.addfile(item, io.BytesIO(b"abc"))
            # An explicit entry for the inferred parent must not count twice.
            parent = tarfile.TarInfo("src/lib")
            parent.type = tarfile.DIRTYPE
            archive.addfile(parent)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload.seek(0)
            with self.assertRaisesRegex(RegistryLimitError, "entry limit"):
                extract_package_archive(payload, root, ArchiveLimits(max_entries=2))
            self.assertEqual(list(root.iterdir()), [])
            payload.seek(0)
            tree = extract_package_archive(payload, root, ArchiveLimits(max_entries=3))
            self.assertEqual([item.path for item in tree.entries], ["src", "src/lib", "src/lib/value.nb"])
            self.assertEqual((root / "src/lib/value.nb").read_bytes(), b"abc")

    def test_archive_order_and_size_limits_for_nested_and_empty_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory)
            (package / "z").mkdir()
            (package / "z" / "empty").touch()
            (package / "a").mkdir()
            (package / "a" / "body").write_bytes(b"x" * (IO_CHUNK_BYTES + 1))
            (package / "a.txt").write_bytes(b"last")
            output = io.BytesIO()
            with self.assertRaisesRegex(RegistryLimitError, "entry limit"):
                write_package_archive(package, output, ArchiveLimits(max_entries=4))
            self.assertEqual(output.tell(), 0)
            limits = ArchiveLimits(max_entries=5, max_total_bytes=IO_CHUNK_BYTES + 5)
            size = write_package_archive(package, output, limits)
            self.assertEqual(size, len(output.getvalue()))
            output.seek(0)
            with tarfile.open(fileobj=output, mode="r:gz") as archive:
                self.assertEqual(archive.getnames(), ["a", "a.txt", "a/body", "z", "z/empty"])
                self.assertEqual(archive.getmember("z/empty").size, 0)
                with archive.extractfile("a/body") as body:
                    self.assertEqual(body.read(), b"x" * (IO_CHUNK_BYTES + 1))

    def test_archive_rejects_source_change_after_enumeration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory)
            member = package / "value.nb"
            member.write_bytes(b"before")

            class ConcurrentSave(io.BytesIO):
                def write(self, data: bytes) -> int:
                    if not self.tell():
                        member.write_bytes(b"a later save")
                    return super().write(data)

            with self.assertRaisesRegex(RegistryResourceError, "changed"):
                write_package_archive(package, ConcurrentSave())
            self.assertEqual(member.read_bytes(), b"a later save")

    def test_publish_archive_must_match_the_validated_package(self) -> None:
        identity = PackageIdentity("snapshot_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "package"
            write_package(root, identity, "one")
            _, validated = validate_package_root(root, identity)
            output = io.BytesIO()
            write_package_archive(root, output, expected_tree=validated)
            self.assertGreater(output.tell(), 0)
            member = root / "src" / "lib.nb"
            old = member.read_bytes()
            changed = old.replace(b"one", b"two")
            self.assertNotEqual(old, changed)
            member.write_bytes(changed)
            with self.assertRaisesRegex(RegistryResourceError, "changed since validation"):
                write_package_archive(root, io.BytesIO(), expected_tree=validated)

    def test_copy_completes_short_writes_and_preserves_next_frame(self) -> None:
        payload = bytes(range(256)) * (IO_CHUNK_BYTES // 256 + 1)
        source = io.BytesIO(payload + b"next")
        destination = FragmentedBuffer(len(payload), 127)
        count = copy_bounded(
            source, destination, maximum=len(payload), expected_length=len(payload)
        )
        self.assertEqual(count, len(payload))
        self.assertEqual(destination.getvalue(), payload)
        self.assertEqual(source.read(), b"next")

    def test_copy_stops_on_zero_progress(self) -> None:
        destination = FragmentedBuffer(5, 3)
        with self.assertRaises(RegistryResourceError):
            copy_bounded(io.BytesIO(b"1234567"), destination, maximum=7)
        self.assertEqual(destination.getvalue(), b"12345")

    def test_unavailable_input_is_not_end_of_stream(self) -> None:
        reader, writer = socket.socketpair()
        with reader, writer:
            reader.setblocking(False)
            with (
                reader.makefile("rb", buffering=0) as source,
                self.assertRaises(RegistryResourceError),
            ):
                read_bounded(source, maximum=4)
            with (
                reader.makefile("rb", buffering=0) as source,
                self.assertRaises(RegistryResourceError),
            ):
                copy_bounded(source, io.BytesIO(), maximum=4)

    def test_stream_limits_are_checked_before_reading(self) -> None:
        for maximum, expected in ((-2, None), (3, -1), (3, 4)):
            with self.subTest(maximum=maximum, expected=expected):
                source = io.BytesIO(b"1234next")
                destination = io.BytesIO()
                with self.assertRaises(RegistryResourceError):
                    copy_bounded(
                        source, destination, maximum=maximum, expected_length=expected
                    )
                self.assertEqual((source.tell(), destination.getvalue()), (0, b""))
                with self.assertRaises(RegistryResourceError):
                    read_bounded(source, maximum=maximum, expected_length=expected)
                self.assertEqual(source.tell(), 0)

    def test_unframed_stream_stops_at_the_first_excess_byte(self) -> None:
        source = io.BytesIO(b"12345next")
        with self.assertRaises(RegistryLimitError):
            copy_bounded(source, io.BytesIO(), maximum=4)
        self.assertEqual(source.read(), b"next")
        with self.assertRaises(RegistryResourceError):
            read_bounded(io.BytesIO(b"12345"), maximum=6, expected_length=4)

    def test_content_length_exceeds_python_integer_conversion_limit(self) -> None:
        for parse in (parse_content_length, optional_content_length):
            with self.subTest(parser=parse.__name__):
                headers = Message()
                headers.add_header("Content-Length", "0" * 5000 + "4")
                self.assertEqual(parse(headers, maximum=4), 4)
                headers.replace_header("Content-Length", "9" * 5000)
                with self.assertRaises(RegistryLimitError):
                    parse(headers, maximum=4)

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
