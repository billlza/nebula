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
    RegistryCleanupError,
    RegistryContainmentError,
    RegistryRoot,
    RegistryTransactionError,
)


def write_payload(root: Path, value: str) -> None:
    (root / "src").mkdir(parents=True)
    (root / "src" / "value.txt").write_text(value, encoding="utf-8")


class RegistryTransactionTests(unittest.TestCase):
    def test_unchanged_commit_is_final_even_when_replacement_is_allowed(self) -> None:
        identity = PackageIdentity("same_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            with registry.transaction(identity, force=False) as original:
                write_payload(original.payload_root, "one")
                target = original.commit().target
            with registry.transaction(identity, force=True) as transaction:
                write_payload(transaction.payload_root, "one")
                self.assertEqual(transaction.commit().status, "unchanged")
                (transaction.payload_root / "src" / "value.txt").write_text("two", encoding="utf-8")
                with self.assertRaisesRegex(RegistryTransactionError, "already committed"):
                    transaction.commit()
            self.assertEqual((target / "src" / "value.txt").read_text(encoding="utf-8"), "one")
            with self.assertRaisesRegex(RegistryTransactionError, "already committed"), transaction:
                self.fail("committed transaction reopened")
            self.assertEqual(list(registry.staging_root.iterdir()), [])
            self.assertEqual(list(registry.rollback_root.iterdir()), [])

    def test_abandoned_transaction_cannot_commit_a_retained_snapshot(self) -> None:
        identity = PackageIdentity("staged_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            with registry.transaction(identity, force=False) as original:
                write_payload(original.payload_root, "one")
                original.commit()
            with registry.transaction(identity, force=False) as transaction:
                write_payload(transaction.payload_root, "one")
                snapshot = snapshot_tree(transaction.payload_root)
            with self.assertRaisesRegex(RegistryTransactionError, "not open"):
                transaction.commit(snapshot)
            self.assertIsNone(transaction.work_root)
            self.assertIsNone(transaction.payload_root)
            self.assertIsNone(transaction.archive_path)
            self.assertEqual(list(registry.staging_root.iterdir()), [])
            with registry.lock(identity, exclusive=True) as acquired:
                self.assertIsNotNone(acquired.descriptor)

    def test_nested_lock_entry_preserves_the_outer_descriptor(self) -> None:
        identity = PackageIdentity("nested_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            lock = registry.lock(identity, exclusive=False)
            with lock:
                descriptor = lock.descriptor
                self.assertIsNotNone(descriptor)
                before = os.fstat(descriptor)
                with self.assertRaisesRegex(RegistryTransactionError, "already open"), lock:
                    self.fail("a lock entered twice")
                self.assertEqual(lock.descriptor, descriptor)
                self.assertTrue(os.path.samestat(before, os.fstat(lock.descriptor)))
            self.assertIsNone(lock.descriptor)
            with registry.lock(identity, exclusive=True) as acquired:
                self.assertIsNotNone(acquired.descriptor)

    def test_interruption_discards_the_partial_payload_and_releases_the_lock(self) -> None:
        identity = PackageIdentity("interrupted_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            transaction = registry.transaction(identity, force=False)
            with self.assertRaises(KeyboardInterrupt), transaction:
                write_payload(transaction.payload_root, "partial")
                raise KeyboardInterrupt()
            self.assertIsNone(transaction.payload_root)
            self.assertEqual(list(registry.staging_root.iterdir()), [])
            with registry.lock(identity, exclusive=True) as acquired:
                self.assertIsNotNone(acquired.descriptor)

    def test_already_discarded_staging_still_releases_the_lock(self) -> None:
        identity = PackageIdentity("discarded_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            with registry.transaction(identity, force=False) as transaction:
                transaction.payload_root.rmdir()
                transaction.work_root.rmdir()
            self.assertIsNone(transaction.work_root)
            with registry.lock(identity, exclusive=True) as acquired:
                self.assertIsNotNone(acquired.descriptor)

    def test_cleanup_failure_invalidates_paths_and_releases_the_lock(self) -> None:
        identity = PackageIdentity("failed_cleanup_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            transaction = registry.transaction(identity, force=False)
            with self.assertRaises(RegistryCleanupError), transaction:
                staged = transaction.work_root
                staged.rename(Path(directory) / "moved-staging")
                staged.write_text("unrelated", encoding="utf-8")
            self.assertEqual(staged.read_text(encoding="utf-8"), "unrelated")
            self.assertIsNone(transaction.work_root)
            self.assertIsNone(transaction.payload_root)
            self.assertIsNone(transaction.archive_path)
            with registry.lock(identity, exclusive=True) as acquired:
                self.assertIsNotNone(acquired.descriptor)

    def test_transaction_initialization_failure_cleans_staging_and_lock(self) -> None:
        identity = PackageIdentity("cleanup_pkg", "1.0.0")
        with tempfile.TemporaryDirectory() as directory:
            registry = RegistryRoot(Path(directory) / "registry")
            real_mkdir = Path.mkdir

            def fail_payload_mkdir(path: Path, *args, **kwargs) -> None:
                if path.name == "payload":
                    raise OSError("injected payload-directory failure")
                real_mkdir(path, *args, **kwargs)

            transaction = registry.transaction(identity, force=False)
            with (
                mock.patch.object(Path, "mkdir", fail_payload_mkdir),
                self.assertRaises(OSError),
                transaction,
            ):
                self.fail("transaction unexpectedly initialized")
            self.assertIsNone(transaction.work_root)
            self.assertIsNone(transaction.payload_root)
            self.assertIsNone(transaction.archive_path)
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

            with (
                self.assertRaises(RegistryTransactionError),
                registry.transaction(identity, force=True) as transaction,
            ):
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
