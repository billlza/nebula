from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

import registry_transaction as transaction_module
from registry_archive import snapshot_tree
from registry_contract import PackageIdentity
from registry_transaction import (
    RegistryContainmentError,
    RegistryRoot,
    RegistryTransactionError,
)


def write_payload(root: Path, value: str) -> None:
    (root / "src").mkdir(parents=True)
    (root / "src" / "value.txt").write_text(value, encoding="utf-8")


class RegistryTransactionTests(unittest.TestCase):
    def test_transaction_initialization_failure_cleans_staging_and_lock(self) -> None:
        identity = PackageIdentity("cleanup_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            real_mkdir = Path.mkdir

            def fail_payload_mkdir(path: Path, *args, **kwargs) -> None:
                if path.name == "payload":
                    raise OSError("injected payload-directory failure")
                real_mkdir(path, *args, **kwargs)

            with mock.patch.object(Path, "mkdir", fail_payload_mkdir):
                with self.assertRaises(OSError):
                    with registry.transaction(identity, force=False):
                        self.fail("transaction unexpectedly initialized")
            self.assertEqual(list(registry.staging_root.iterdir()), [])
            with registry.lock(identity, exclusive=True) as acquired:
                self.assertIsNotNone(acquired.descriptor)

    def test_maximum_identity_has_a_bounded_lock_and_staging_name(self) -> None:
        identity = PackageIdentity("a" * 128, "1" + "b" * 127)
        self.assertLessEqual(len(identity.lock_name.encode("ascii")), 255)
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            with registry.transaction(identity, force=False) as transaction:
                self.assertIsNotNone(transaction.payload_root)

    def test_publish_unchanged_and_force_replace_are_complete(self) -> None:
        identity = PackageIdentity("atomic_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            with registry.transaction(identity, force=False) as transaction:
                write_payload(transaction.payload_root, "old")
                published = transaction.commit(snapshot_tree(transaction.payload_root))
            self.assertEqual(published.status, "published")

            with registry.transaction(identity, force=False) as transaction:
                write_payload(transaction.payload_root, "old")
                unchanged = transaction.commit(snapshot_tree(transaction.payload_root))
            self.assertEqual(unchanged.status, "unchanged")

            with registry.transaction(identity, force=True) as transaction:
                write_payload(transaction.payload_root, "new")
                replaced = transaction.commit(snapshot_tree(transaction.payload_root))
            self.assertEqual(replaced.status, "replaced")
            self.assertEqual((replaced.target / "src" / "value.txt").read_text(), "new")
            self.assertEqual(list(registry.rollback_root.iterdir()), [])
            self.assertEqual(list(registry.staging_root.iterdir()), [])

    def test_force_publish_failure_restores_previous_tree(self) -> None:
        identity = PackageIdentity("rollback_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            with registry.transaction(identity, force=False) as transaction:
                write_payload(transaction.payload_root, "old")
                target = transaction.commit(snapshot_tree(transaction.payload_root)).target

            real_rename = os.rename
            call_count = 0

            def fail_new_publication(source, destination):
                nonlocal call_count
                call_count += 1
                if call_count == 2:
                    raise OSError("injected publication failure")
                return real_rename(source, destination)

            with self.assertRaises(RegistryTransactionError):
                with registry.transaction(identity, force=True) as transaction:
                    write_payload(transaction.payload_root, "new")
                    with mock.patch.object(transaction_module.os, "rename", fail_new_publication):
                        transaction.commit(snapshot_tree(transaction.payload_root))

            self.assertEqual((target / "src" / "value.txt").read_text(), "old")
            self.assertEqual(list(registry.rollback_root.iterdir()), [])
            self.assertEqual(list(registry.staging_root.iterdir()), [])

    @unittest.skipUnless(hasattr(os, "symlink"), "host has no symlink support")
    def test_package_parent_symlink_is_rejected_without_touching_sentinel(self) -> None:
        identity = PackageIdentity("linked_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root / "outside"
            outside.mkdir()
            sentinel = outside / "sentinel.txt"
            sentinel.write_text("unchanged", encoding="utf-8")
            registry = RegistryRoot(root / "registry")
            try:
                os.symlink(outside, registry.path / identity.name, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"symlink creation unavailable: {exc}")
            with self.assertRaises(RegistryContainmentError):
                registry.package_path(identity)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")


if __name__ == "__main__":
    unittest.main()
