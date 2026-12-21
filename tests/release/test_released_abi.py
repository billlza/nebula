"""Offline input-boundary tests. None of the parser fixtures are executed."""

from __future__ import annotations

import io
import json
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    from abi_artifacts import (
        check_attestation,
        check_image,
        check_sums,
        copy_bytes,
        image_target,
        native_target,
        release_compiler,
        snapshot,
        unpack,
        version_number,
    )
    from release_lib import SUPPORTED_TARGETS, sha256_file
    from reproducible_archive import write_reproducible_tar_gz, write_reproducible_zip
    from verify_released_abi import stage_hosts
finally:
    sys.path.pop(0)


def header(target: str, *, library: bool = False) -> bytes:
    # Only the header bytes under test. No executable code.
    data = bytearray(120)
    if target.startswith("darwin-"):
        data[:4] = b"\xcf\xfa\xed\xfe"
        data[4:8] = (0x0100000C if target.endswith("arm64") else 0x01000007).to_bytes(
            4, "little"
        )
        data[12] = 6 if library else 2
    elif target == "linux-x86_64":
        data[:7] = b"\x7fELF\x02\x01\x01"
        data[16], data[18], data[32], data[54], data[56] = 3, 62, 64, 56, 1
        data[64] = 1 if library else 3
    elif target == "windows-x86_64":
        data[:2], data[60] = b"MZ", 64
        data[64:70] = b"PE\0\0\x64\x86"
        data[86], data[87] = 2, 32 if library else 0
        data[88:90] = b"\x0b\x02"
    else:
        raise ValueError(target)
    return bytes(data)


class ReplayInputTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.file = self.root / "artifact"
        self.out = self.root / "out"

    def test_copy_checks_external_pin_and_is_independent(self) -> None:
        self.file.write_bytes(b"original")
        digest = sha256_file(self.file)
        self.assertEqual(snapshot(self.file, self.out, digest=digest), digest)
        self.file.write_bytes(b"modified")
        self.assertEqual(self.out.read_bytes(), b"original")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            snapshot(self.file, self.root / "bad", digest=digest)
        with self.assertRaises(FileExistsError):
            snapshot(self.file, self.out)
        self.assertEqual(self.out.read_bytes(), b"original")

    def test_copy_rejects_paths_aliases_and_size_changes(self) -> None:
        self.file.write_bytes(b"local")
        with self.assertRaisesRegex(ValueError, "invalid artifact path"):
            snapshot(self.root / "dir" / ".." / self.file.name, self.out)
        with self.assertRaisesRegex(ValueError, "bounded regular"):
            snapshot(self.root, self.out)
        with self.assertRaisesRegex(ValueError, "bounded regular"):
            snapshot(self.file, self.out, limit=4)
        self.out.hardlink_to(self.file)
        with self.assertRaisesRegex(ValueError, "bounded regular"):
            snapshot(self.out, self.root / "new")
        with self.assertRaisesRegex(OSError, "incomplete"):
            copy_bytes(io.BytesIO(b"short"), self.root / "short", 6)
        with self.assertRaisesRegex(ValueError, "size changed"):
            copy_bytes(io.BytesIO(b"long"), self.root / "long", 3)

    def test_target_and_role_checks(self) -> None:
        for name, target in SUPPORTED_TARGETS.items():
            for library in (False, True):
                with self.subTest(name=name, library=library):
                    self.file.write_bytes(header(name, library=library))
                    self.assertEqual(image_target(self.file, library=library), target)
                    with self.assertRaises(ValueError):
                        image_target(self.file, library=not library)
                    different = next(
                        t for t in SUPPORTED_TARGETS.values() if t != target
                    )
                    with self.assertRaisesRegex(ValueError, "expected"):
                        check_image(self.file, different, library=library)
        self.file.write_bytes(b"not an executable")
        with self.assertRaises(ValueError):
            native_target(self.file)
        foreign = "darwin-arm64" if sys.platform != "darwin" else "linux-x86_64"
        self.file.write_bytes(header(foreign))
        with self.assertRaisesRegex(ValueError, "non-native"):
            native_target(self.file)

    def test_duplicate_or_mismatched_retained_hosts(self) -> None:
        self.file.write_bytes(header("darwin-arm64"))
        pin = sha256_file(self.file)
        target = SUPPORTED_TARGETS["darwin-arm64"]
        duplicate = {key: (self.file, pin) for key in ("c11", "c++20")}
        with self.assertRaisesRegex(ValueError, "independent"):
            stage_hosts(duplicate, self.root, target)
        self.out.mkdir()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            stage_hosts({"c11": (self.file, "f" * 64)}, self.out, target)

    def test_checksum_format_and_exact_archive_binding(self) -> None:
        pin = "a" * 64
        name = "nebula-v0.9.0-linux-x86_64.tar.gz"
        line = f"{pin}  {name}\n".encode()
        check_sums(line, name, pin)
        for data in (
            b"",
            line * 2,
            line.strip(),
            line.replace(b"  ", b" "),
            line.replace(b"linux", b"darwin"),
            line.replace(b"  ", b"  ../"),
            line.replace(pin.encode(), b"1" * 64),
            line + b"garbage\n",
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                check_sums(data, name, pin)

    def test_version_commit_and_trust_source(self) -> None:
        self.assertLess(version_number("0.9.0"), version_number("0.10.0"))
        for value in ("v0.1.0", "0.1", "0.01.0", "../0.1.0", "0.0.1/other"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                version_number(value)
        inputs = (self.root, SUPPORTED_TARGETS["linux-x86_64"], "0.1.0")
        with self.assertRaisesRegex(ValueError, "source commit"):
            release_compiler(*inputs, "main", "f" * 64, self.file, self.out)
        with self.assertRaisesRegex(ValueError, "independently"):
            release_compiler(*inputs, "a" * 40, "f" * 64, self.file, self.out)

    def test_verified_statement_is_required_even_after_exit_zero(self) -> None:
        digest = "b" * 64
        statement = {
            "predicateType": "https://slsa.dev/provenance/v1",
            "subject": [{"digest": {"sha256": digest}}],
        }
        payload = [{"verificationResult": {"statement": statement}}]
        check_attestation(json.dumps(payload), digest)
        for response in ("", "[]", "{}", "[null]", json.dumps(payload)):
            with self.subTest(response=response), self.assertRaises(ValueError):
                check_attestation(response, "c" * 64)
        statement["predicateType"] = "https://spdx.dev/Document/v2.3"
        with self.assertRaisesRegex(ValueError, "SLSA"):
            check_attestation(json.dumps(payload), digest)

    def test_reproducible_archive_layout_for_all_targets(self) -> None:
        for name, target in SUPPORTED_TARGETS.items():
            with self.subTest(target=name):
                stage = self.root / f"nebula-v0.9.0-{name}"
                binary = stage / "bin" / target.binary_name
                binary.parent.mkdir(parents=True)
                binary.write_bytes(header(name))
                write = (
                    write_reproducible_zip
                    if target.archive_kind == "zip"
                    else write_reproducible_tar_gz
                )
                write(stage, self.file, 0)
                restored = unpack(self.file, self.root / name, stage.name, target)
                self.assertEqual(restored.read_bytes(), binary.read_bytes())

    def test_unsafe_tar_member(self) -> None:
        target = SUPPORTED_TARGETS["linux-x86_64"]
        for index, (name, kind) in enumerate(
            (
                ("stage/../../outside", tarfile.REGTYPE),
                ("other/nebula", tarfile.REGTYPE),
                ("stage/alias", tarfile.SYMTYPE),
                ("stage/alias", tarfile.LNKTYPE),
                ("stage/fifo", tarfile.FIFOTYPE),
            )
        ):
            with self.subTest(name=name, kind=kind):
                with tarfile.open(self.file, "w:gz") as archive:
                    item = tarfile.TarInfo(name)
                    item.type = kind
                    archive.addfile(item)
                with self.assertRaisesRegex(ValueError, "member"):
                    unpack(self.file, self.root / str(index), "stage", target)
        self.assertFalse((self.root / "outside").exists())

    def test_unsafe_zip_member(self) -> None:
        target = SUPPORTED_TARGETS["windows-x86_64"]
        for index, (name, kind) in enumerate(
            (
                ("stage/../../outside", stat.S_IFREG),
                ("stage/aux.txt", stat.S_IFREG),
                ("stage/file:stream", stat.S_IFREG),
                ("stage/exe", stat.S_IFLNK),
                ("stage/BIN", stat.S_IFREG),
                ("stage/alias.", stat.S_IFREG),
            )
        ):
            with self.subTest(name=name):
                with zipfile.ZipFile(self.file, "w") as archive:
                    for path in ("stage/bin", name):
                        item = zipfile.ZipInfo(path)
                        item.create_system = 3
                        item.external_attr = (kind | 0o644) << 16
                        archive.writestr(item, b"x")
                with self.assertRaisesRegex(ValueError, "member"):
                    unpack(self.file, self.root / str(index), "stage", target)
        self.assertFalse((self.root / "outside").exists())
