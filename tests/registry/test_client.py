from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock


REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

import client
from registry_contract import PackageIdentity, RegistryEndpoint
from registry_resources import MAX_CLOSURE_PACKAGES, RegistryLimitError


class DependencyClosureBoundsTests(unittest.TestCase):
    def test_pending_and_visited_packages_share_one_global_bound(self) -> None:
        root = PackageIdentity("root_pkg", "1")
        fanout = tuple(
            PackageIdentity(f"pkg{index:04d}", "1")
            for index in range(MAX_CLOSURE_PACKAGES)
        )
        endpoint = RegistryEndpoint.parse("https://registry.example")
        with (
            mock.patch.object(client, "collect_version_dependencies", return_value=[root]),
            mock.patch.object(
                client,
                "mirror_package",
                return_value=client.MirrorResult(Path("unused"), fanout),
            ) as mirror,
        ):
            with self.assertRaisesRegex(RegistryLimitError, "1024-package limit"):
                client.mirror_dependency_closure(
                    endpoint,
                    None,
                    Path("unused.toml"),
                    object(),
                    1.0,
                )
        mirror.assert_called_once()

    def test_duplicate_dependencies_are_not_rescheduled(self) -> None:
        root = PackageIdentity("root_pkg", "1")
        child = PackageIdentity("child_pkg", "1")
        endpoint = RegistryEndpoint.parse("https://registry.example")

        def mirrored(
            _endpoint: object,
            _token: object,
            identity: PackageIdentity,
            _registry: object,
            _timeout: float,
        ) -> client.MirrorResult:
            dependencies = (child, child) if identity == root else (root,)
            return client.MirrorResult(Path("unused"), dependencies)

        with (
            mock.patch.object(client, "collect_version_dependencies", return_value=[root, root]),
            mock.patch.object(client, "mirror_package", side_effect=mirrored) as mirror,
        ):
            client.mirror_dependency_closure(
                endpoint,
                None,
                Path("unused.toml"),
                object(),
                1.0,
            )

        self.assertEqual([root, child], [call.args[2] for call in mirror.call_args_list])

    def test_duplicate_initial_dependencies_do_not_consume_the_global_bound(self) -> None:
        root = PackageIdentity("root_pkg", "1")
        endpoint = RegistryEndpoint.parse("https://registry.example")
        duplicates = [root] * (MAX_CLOSURE_PACKAGES + 1)
        with (
            mock.patch.object(client, "collect_version_dependencies", return_value=duplicates),
            mock.patch.object(
                client,
                "mirror_package",
                return_value=client.MirrorResult(Path("unused"), ()),
            ) as mirror,
        ):
            client.mirror_dependency_closure(
                endpoint,
                None,
                Path("unused.toml"),
                object(),
                1.0,
            )

        mirror.assert_called_once()


if __name__ == "__main__":
    unittest.main()
