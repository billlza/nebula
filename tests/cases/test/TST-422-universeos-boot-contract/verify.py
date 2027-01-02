"""Run the portable transfer checks even on hosts without the pinned boot tools."""

import io
import os
import sys
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, os.environ["NEBULA_TESTS_ROOT"])

from universeos_boot.elf import inspect_kernel
from universeos_boot.media import GUEST_FAILURES, SERIAL, read_iso
from universeos_boot.verified import (
    Rejected,
    archive,
    execute,
    publish,
    sha,
    snapshot,
    unpack,
)


class TransferTests(unittest.TestCase):
    def test_round_trip_and_corruption(self):
        files = {"a": b"boot-data", "b": b"kernel-bytes"}
        evidence = {"n": 7}
        bundle = archive("link", files, evidence)
        self.assertEqual(unpack(bundle, "link", set(files)), (files, evidence))
        self.assertEqual(
            bundle, archive("link", dict(reversed(files.items())), evidence)
        )
        for raw in (
            b"",
            bundle[:-1],
            bundle + b"x",
            b"x" + bundle,
            bundle.replace(b"kernel-bytes", b"broken-bytes"),
            bundle.replace(b"PK\x01\x02", b"PK\x03\x04", 1),
            bundle[:-12] + b"\xff" * 4 + bundle[-8:],
        ):
            with self.assertRaises(Rejected):
                unpack(raw, "link", set(files))
        with self.assertRaisesRegex(Rejected, "digest mismatch"):
            unpack(bundle, "image", set(files))
        with self.assertRaises(Rejected):
            unpack(bundle, "link", {"b", "missing"})
        with self.assertRaises(Rejected):
            archive("run", {"../escape": b"x"}, {})

    def test_receipt_and_members(self):
        for receipt, compression in (
            (b"[]", zipfile.ZIP_STORED),
            (b'{"evidence":false}', zipfile.ZIP_STORED),
            (b'{"evidence":{}}', zipfile.ZIP_DEFLATED),
            (b"[" * 6000 + b"]" * 6000, zipfile.ZIP_STORED),
            (b"0" * 16385, zipfile.ZIP_STORED),
        ):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w", compression=compression) as z:
                z.writestr("receipt.json", receipt)
                z.writestr("x", b"payload")
            with self.assertRaises(Rejected):
                unpack(stream.getvalue(), "image", {"x"})

    def test_wrong_formats(self):
        with self.assertRaises(Rejected):
            inspect_kernel(b"\x7fELF" + bytes(128))
        with self.assertRaises(Rejected):
            read_iso(bytes(40 * 2048), b"kernel")


if os.name == "posix":

    class HostTests(unittest.TestCase):
        def test_publication_and_pin(self):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                out = root / "result"

                def emit(content):
                    with TemporaryDirectory(dir=root) as staging:
                        try:
                            return publish(Path(staging), out, content)
                        except FileExistsError:
                            return "occupied"

                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(emit, [b"first", b"second"]))
                self.assertCountEqual(results, ["occupied", sha(out.read_bytes())])
                self.assertIn(
                    snapshot(out, 6, sha(out.read_bytes())), (b"first", b"second")
                )
                with self.assertRaisesRegex(Rejected, "digest mismatch"):
                    snapshot(out, 6, "0" * 64)
                with self.assertRaisesRegex(Rejected, "size out of bounds"):
                    snapshot(out, 1)
                link = root / "link"
                link.symlink_to(out)
                with self.assertRaises(OSError):
                    snapshot(link, 6)
                pipe = root / "pipe"
                os.mkfifo(pipe)
                with self.assertRaisesRegex(Rejected, "expected regular file"):
                    snapshot(pipe, 6)

        def test_false_success(self):
            with TemporaryDirectory() as tmp:
                for body, error in (
                    ("pass", "guest stopped without a completion signal"),
                    ("raise SystemExit(73)", "insufficient usable memory"),
                    ("raise SystemExit(79)", "physical frame pool exhausted"),
                    ("raise SystemExit(81)", "unsupported CPU or paging mode"),
                    ("raise SystemExit(83)", "invalid kernel or task page tables"),
                    ("raise SystemExit(85)", "invalid scheduler selection"),
                    ("raise SystemExit(87)", "invalid supervisor return"),
                    ("raise SystemExit(89)", "unexpected user process outcome"),
                    ("raise SystemExit(91)", "incomplete address space reclamation"),
                    ("raise SystemExit(93)", "missing preemption or APIC failure"),
                    ("raise SystemExit(35)", "COM1 transmit failed"),
                    ("raise SystemExit(97)", "invalid opcode or Nebula trap"),
                    ("print('prefix')\nraise SystemExit(33)", "unexpected COM1 data"),
                    (
                        "import sys\nprint('bad', file=sys.stderr)\nraise SystemExit(33)",
                        "emulator diagnostic",
                    ),
                    ("import time\ntime.sleep(30)", "exceeded"),
                ):
                    with self.assertRaisesRegex(Rejected, error):
                        execute(
                            Path(tmp),
                            [sys.executable, "-IB", "-c", body],
                            1 if "sleep" in body else 15,
                            status=33,
                            serial=SERIAL,
                            failures=GUEST_FAILURES,
                        )


if __name__ == "__main__":
    if not unittest.main(exit=False).result.wasSuccessful():
        sys.exit(1)
    print("boot-boundaries-ok")
