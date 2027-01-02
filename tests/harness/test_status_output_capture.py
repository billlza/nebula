"""Keep the output window independent of pipe boundaries and preserve worker errors."""

from __future__ import annotations

import os
import threading
import unittest
from contextlib import ExitStack

from tests.lib.process_containment import (
    BoundedOutputCollector,
    InvocationError,
    _CapturedStreams,
)


def expected_output(data: bytes, limit: int) -> str:
    if len(data) <= limit:
        return data.decode("utf-8", errors="replace")
    head = data[: (limit + 1) // 2]
    tail = data[len(data) - limit // 2 :]
    return (
        head.decode("utf-8", errors="replace")
        + f"\n[nebula-output-truncated] omitted {len(data) - limit} of {len(data)} bytes\n"
        + tail.decode("utf-8", errors="replace")
    )


class OutputCaptureTests(unittest.TestCase):
    if os.name == "posix":

        def test_pipe_writer_lifetime_is_independent_of_pending_output(self) -> None:
            entered = threading.Event()
            release = threading.Event()

            def hold_first_chunk(chunk: bytes) -> None:
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("collector synchronization failed")

            reader, writer = os.pipe()
            with (
                os.fdopen(reader, "rb", buffering=0) as stream,
                os.fdopen(writer, "wb", buffering=0) as sink,
            ):
                collector = BoundedOutputCollector(
                    stream, chunk_observer=hold_first_chunk
                ).start()
                streams = _CapturedStreams(collector, None)
                try:
                    sink.write(b"first")
                    self.assertTrue(entered.wait(5))
                    self.assertTrue(streams.has_posix_writers())
                    sink.write(b"queued")
                    self.assertTrue(streams.has_posix_writers())
                    sink.close()
                    self.assertFalse(streams.all_finished())
                    self.assertFalse(streams.has_posix_writers())
                    release.set()
                    self.assertEqual(streams.finish(), ("firstqueued", ""))
                    self.assertFalse(streams.has_posix_writers())
                finally:
                    release.set()
                    streams.abort()

    def test_snapshots_through_partial_writes_and_wraps(self) -> None:
        data = ("半🛰\0abc".encode() + bytes(range(32))) * 6
        for limit in (1, 2, 3, 7, 8, 17, 32, 53, len(data), len(data) + 1):
            for step in (1, 2, 3, 7, 8, 9, 32, 59, len(data)):
                with self.subTest(limit=limit, step=step):
                    reader, writer = os.pipe()
                    os.close(writer)
                    with os.fdopen(reader, "rb", buffering=0) as stream:
                        collector = BoundedOutputCollector(
                            stream, max_captured_bytes=limit
                        )
                        self.assertEqual(collector.snapshot(), "")
                        for offset in range(0, len(data), step):
                            collector._retain(data[offset : offset + step])
                            current = data[: offset + step]
                            self.assertEqual(collector.total_bytes, len(current))
                            self.assertEqual(
                                collector.retained_bytes, min(len(current), limit)
                            )
                            self.assertEqual(
                                collector.snapshot(), expected_output(current, limit)
                            )
                        collector.abort()
                        self.assertTrue(stream.closed)

    def test_observer_receives_truncated_bytes_as_well(self) -> None:
        data = bytes(range(256)) * 129
        received = bytearray()
        reader, writer = os.pipe()
        with (
            os.fdopen(reader, "rb", buffering=0) as stream,
            os.fdopen(writer, "wb") as sink,
        ):
            collector = BoundedOutputCollector(
                stream, max_captured_bytes=257, chunk_observer=received.extend
            ).start()
            try:
                sink.write(data)
                sink.close()
                self.assertEqual(collector.finish(), expected_output(data, 257))
                self.assertEqual(received, data)
                self.assertEqual(collector.retained_bytes, 257)
                self.assertTrue(stream.closed)
            finally:
                collector.abort()

    def test_observer_failure_reaches_owner_with_output_and_cause(self) -> None:
        error = ValueError("listener rejected output")

        def reject(chunk: bytes) -> None:
            raise error

        reader, writer = os.pipe()
        with (
            os.fdopen(reader, "rb", buffering=0) as stream,
            os.fdopen(writer, "wb") as sink,
        ):
            sink.write(b"observed")
            sink.close()
            collector = BoundedOutputCollector(stream, chunk_observer=reject).start()
            for complete in (collector.finish, collector.abort):
                with self.assertRaisesRegex(
                    InvocationError, "listener rejected output"
                ) as failure:
                    complete()
                self.assertTrue(stream.closed)
                self.assertEqual(failure.exception.output, "observed")
                self.assertIs(failure.exception.__cause__, error)

    def test_both_streams_report_their_original_failures(self) -> None:
        def reject(chunk: bytes) -> None:
            raise ValueError(chunk.decode("ascii"))

        with ExitStack() as stack:
            collectors = []
            for data in (b"output", b"diagnostic"):
                reader, writer = os.pipe()
                stream = stack.enter_context(os.fdopen(reader, "rb", buffering=0))
                with os.fdopen(writer, "wb") as sink:
                    sink.write(data)
                collectors.append(
                    BoundedOutputCollector(stream, chunk_observer=reject).start()
                )
            streams = _CapturedStreams(*collectors)
            for complete in (streams.finish, streams.abort):
                with self.assertRaises(InvocationError) as failure:
                    complete()
                self.assertTrue(streams.all_finished())
                self.assertEqual(
                    failure.exception.output,
                    "output\n[nebula-command-stderr]\ndiagnostic",
                )
                cause = failure.exception.__cause__
                self.assertIsInstance(cause, ExceptionGroup)
                self.assertEqual(len(cause.exceptions), 2)
                for error, name in zip(
                    cause.exceptions, ("output", "diagnostic"), strict=True
                ):
                    self.assertIsInstance(error, InvocationError)
                    self.assertIsInstance(error.__cause__, ValueError)
                    self.assertEqual(str(error.__cause__), name)
