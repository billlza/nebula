from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path


REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

from registry_archive import write_package_archive
from client import http_download, http_json, http_put_archive
from registry_contract import PackageIdentity, RegistryContractError, RegistryEndpoint
from registry_resources import RegistryLimitError
from registry_transaction import RegistryRoot
from server import ListingBudget, RegistryHandler, RegistryServer, validate_bind_policy


class ServerStartupPolicyTests(unittest.TestCase):
    def test_non_loopback_plain_http_is_rejected_by_default(self) -> None:
        with self.assertRaises(RegistryContractError):
            validate_bind_policy("0.0.0.0", False)
        validate_bind_policy("127.0.0.1", False)
        validate_bind_policy("0.0.0.0", True)

    def test_listing_budget_is_global_across_nested_directories(self) -> None:
        budget = ListingBudget(2)
        budget.consume()
        budget.consume()
        with self.assertRaisesRegex(RegistryLimitError, "10000-entry limit"):
            budget.consume()


class LoopbackRegistryTests(unittest.TestCase):
    def test_bounded_publish_list_and_download_round_trip(self) -> None:
        identity = PackageIdentity("http_pkg", "1.0.0+build")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "package"
            (package / "src").mkdir(parents=True)
            (package / "src" / "lib.nb").write_text("module lib\n", encoding="utf-8")
            (package / "nebula.toml").write_text(
                "schema_version = 1\n[package]\n"
                'name = "http_pkg"\nversion = "1.0.0+build"\n'
                'entry = "src/lib.nb"\nsrc_dir = "src"\n',
                encoding="utf-8",
            )
            (package / "nebula-package.toml").write_text(
                'schema_version = 1\nname = "http_pkg"\nversion = "1.0.0+build"\n'
                'source_kind = "registry"\nsource_hint = "http_pkg@1.0.0+build"\n',
                encoding="utf-8",
            )
            archive = root / "package.tar.gz"
            with archive.open("wb") as output:
                write_package_archive(package, output)

            registry = RegistryRoot(root / "registry")
            (registry.path / "server.port").write_text("control file", encoding="utf-8")
            server = RegistryServer(
                ("127.0.0.1", 0),
                RegistryHandler,
                registry=registry,
                token="secret",
                port_file=None,
                request_timeout_seconds=3.0,
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                endpoint = RegistryEndpoint.parse(f"http://127.0.0.1:{server.server_port}")
                published = http_put_archive(endpoint.archive(identity), "secret", archive, 3.0)
                self.assertEqual(published["status"], "published")
                listed = http_json(endpoint.packages(), "secret", 3.0)
                self.assertEqual(
                    listed,
                    {"packages": [{"name": "http_pkg", "versions": ["1.0.0+build"]}]},
                )
                downloaded = root / "download.tar.gz"
                http_download(endpoint.archive(identity), "secret", 3.0, downloaded)
                self.assertGreater(downloaded.stat().st_size, 0)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5.0)
                self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
