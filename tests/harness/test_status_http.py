from __future__ import annotations

import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_LIB_ROOT = REPO_ROOT / "tests" / "lib"
if str(TEST_LIB_ROOT) not in sys.path:
    sys.path.insert(0, str(TEST_LIB_ROOT))

from concurrent_json_http import (
    MAX_BATCH_REQUESTS,
    MAX_CONCURRENT_REQUESTS,
    ConcurrentJsonHttpClient,
    JsonResponse,
    JsonResponseError,
)
from release_control_plane_lease_context import LeaseScenarioContext, LeaseTokens
from release_control_plane_lease_scenario import run_lease_concurrency_case


class ConcurrentJsonHttpClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = ConcurrentJsonHttpClient("127.0.0.1", 8080, "worker-token")

    def test_post_many_rejects_empty_and_oversized_batches(self) -> None:
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            self.client.post_many("/v1/test", [])
        with self.assertRaisesRegex(ValueError, "fixed request limit"):
            self.client.post_many(
                "/v1/test",
                [{} for _ in range(MAX_BATCH_REQUESTS + 1)],
            )

    def test_post_many_enforces_worker_limit_and_preserves_order(self) -> None:
        lock = threading.Lock()
        first_wave_ready = threading.Event()
        active = 0
        peak = 0
        started = 0

        def fake_post(path: str, body: dict[str, object]) -> JsonResponse:
            nonlocal active, peak, started
            self.assertEqual("/v1/test", path)
            with lock:
                active += 1
                started += 1
                peak = max(peak, active)
                if started == MAX_CONCURRENT_REQUESTS:
                    first_wave_ready.set()
            if not first_wave_ready.wait(timeout=2):
                raise RuntimeError("bounded HTTP workers did not start concurrently")
            time.sleep(0.01)
            with lock:
                active -= 1
            return JsonResponse(status=200, body={"index": body["index"]})

        bodies = [
            {"index": index}
            for index in range(MAX_CONCURRENT_REQUESTS + 4)
        ]
        with mock.patch.object(self.client, "post", side_effect=fake_post):
            responses = self.client.post_many("/v1/test", bodies)

        self.assertEqual(MAX_CONCURRENT_REQUESTS, peak)
        self.assertEqual(
            list(range(len(bodies))),
            [response.body["index"] for response in responses],
        )

    def test_post_rejects_non_object_or_invalid_json_responses(self) -> None:
        with mock.patch(
            "concurrent_json_http.http_request",
            return_value=(200, "[]", []),
        ), self.assertRaisesRegex(JsonResponseError, "expected object"):
            self.client.post("/v1/test", {})
        with mock.patch(
            "concurrent_json_http.http_request",
            return_value=(200, "not-json", []),
        ), self.assertRaisesRegex(JsonResponseError, "invalid JSON"):
            self.client.post("/v1/test", {})

    def test_scenario_boundaries_and_token_roles_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-lease-helper-") as temp_dir:
            root = Path(temp_dir)
            with self.assertRaisesRegex(ValueError, "unsupported"):
                run_lease_concurrency_case(root, "nebula", root / "work", backend="x")
            with self.assertRaisesRegex(ValueError, "non-empty DSN"):
                run_lease_concurrency_case(
                    root,
                    "nebula",
                    root / "work",
                    backend="postgres",
                    postgres_dsn="",
                )
            with self.assertRaisesRegex(ValueError, "must not receive"):
                run_lease_concurrency_case(
                    root,
                    "nebula",
                    root / "work",
                    backend="sqlite",
                    postgres_dsn="postgresql://unused",
                )
        with self.assertRaisesRegex(ValueError, "must be distinct"):
            LeaseTokens("same", "same", "reader", "worker")

    def test_postgres_dsn_file_is_exclusive_and_private(self) -> None:
        with tempfile.TemporaryDirectory(prefix="nebula-lease-dsn-") as temp_dir:
            root = Path(temp_dir)
            context = LeaseScenarioContext(
                binary="nebula",
                root=root,
                service_binary=root / "service",
                ctl_out=root / "ctl",
                state_dir=root / "state",
                tokens=LeaseTokens("admin", "writer", "reader", "worker"),
            )
            with (
                mock.patch.object(
                    LeaseScenarioContext,
                    "prepare",
                    return_value=context,
                ),
                mock.patch(
                    "release_control_plane_lease_scenario._run_lane"
                ) as run_lane,
            ):
                run_lease_concurrency_case(
                    root,
                    "nebula",
                    root,
                    backend="postgres",
                    postgres_dsn="postgresql://secret@example.test/nebula",
                )
                with self.assertRaises(FileExistsError):
                    run_lease_concurrency_case(
                        root,
                        "nebula",
                        root,
                        backend="postgres",
                        postgres_dsn="postgresql://replacement@example.test/nebula",
                    )

            dsn_file = root / "postgres.dsn"
            if os.name == "nt":
                from private_test_files import require_controlled_path

                require_controlled_path(dsn_file, private=True)
            else:
                self.assertEqual(0o600, stat.S_IMODE(dsn_file.stat().st_mode))
            self.assertEqual(
                "postgresql://secret@example.test/nebula",
                dsn_file.read_text(encoding="utf-8"),
            )
            backend_env = run_lane.call_args.args[2]
            self.assertEqual(str(dsn_file), backend_env["APP_POSTGRES_DSN_FILE"])
            self.assertNotIn("postgresql://", repr(backend_env))

    def test_workflow_setup_rejects_empty_or_duplicate_stages(self) -> None:
        context = LeaseScenarioContext(
            binary="nebula",
            root=Path("work"),
            service_binary=Path("service"),
            ctl_out=Path("ctl"),
            state_dir=Path("state"),
            tokens=LeaseTokens("admin", "writer", "reader", "worker"),
        )
        with self.assertRaisesRegex(ValueError, "non-empty and unique"):
            context.setup_workflow("http://127.0.0.1:1", "app", ())
        with self.assertRaisesRegex(ValueError, "non-empty and unique"):
            context.setup_workflow(
                "http://127.0.0.1:1",
                "app",
                ("apply", "apply"),
            )


if __name__ == "__main__":
    unittest.main()
