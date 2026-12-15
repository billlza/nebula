"""Compatibility, equivalence, and safety tests for the split inventory facade."""

from __future__ import annotations

import hashlib
import inspect
import os
import pickle
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import tools.universe_os_gap_analysis as package
from tests.universe_os_gap_analysis.test_inventory import _revision, _write_fixture
from tools.universe_os_gap_analysis import (
    adapter_io,
    inventory_classification,
    inventory_discovery,
    inventory_types,
)
from tools.universe_os_gap_analysis import inventory as facade
from tools.universe_os_gap_analysis.models import (
    ExcludedPath,
    ExecutionState,
    RevisionOrigin,
    SourceCategory,
)

_PUBLIC_NAMES = {
    "AssessmentRevision",
    "ExecutionState",
    "InventoryError",
    "Iterable",
    "Iterator",
    "MAX_ADAPTER_BYTES",
    "Path",
    "PurePosixPath",
    "REQUIRED_SOURCE_CATEGORIES",
    "RepositoryPath",
    "RevisionOrigin",
    "SourceCategory",
    "SourceInventoryDiscoverer",
    "SourceInventoryEntry",
    "annotations",
    "classify_source_path",
    "dataclass",
    "discover_source_inventory",
    "hashlib",
    "json",
    "os",
    "re",
    "stable_id",
    "stat",
}
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.inventory"


class InventoryFacadeCompatibilityTests(unittest.TestCase):
    def test_public_namespace_and_internal_object_identity_are_unchanged(self) -> None:
        self.assertEqual(
            {name for name in vars(facade) if not name.startswith("_")},
            _PUBLIC_NAMES,
        )
        self.assertIs(package.InventoryError, facade.InventoryError)
        self.assertIs(inventory_types.InventoryError, facade.InventoryError)
        self.assertIs(
            package.SourceInventoryDiscoverer,
            facade.SourceInventoryDiscoverer,
        )
        self.assertIs(
            inventory_discovery.SourceInventoryDiscoverer,
            facade.SourceInventoryDiscoverer,
        )
        self.assertIs(
            inventory_classification.classify_source_path,
            facade.classify_source_path,
        )
        self.assertIs(
            package.discover_source_inventory,
            facade.discover_source_inventory,
        )
        self.assertIs(
            inventory_discovery.stat_identity,
            adapter_io.stat_identity,
        )
        self.assertIs(
            inventory_types.REQUIRED_SOURCE_CATEGORIES,
            facade.REQUIRED_SOURCE_CATEGORIES,
        )

    def test_public_types_functions_and_methods_keep_pickle_identity(self) -> None:
        public_objects = (
            facade.InventoryError,
            facade.SourceInventoryDiscoverer,
            facade.classify_source_path,
            facade.discover_source_inventory,
        )
        payload = pickle.dumps(public_objects, protocol=5)
        restored = pickle.loads(payload)
        self.assertTrue(
            all(actual is expected for actual, expected in zip(restored, public_objects))
        )
        self.assertNotIn(b"inventory_types", payload)
        self.assertNotIn(b"inventory_discovery", payload)
        self.assertNotIn(b"inventory_classification", payload)
        for value in public_objects:
            self.assertEqual(value.__module__, _PUBLIC_MODULE)
        for name, attribute in vars(facade.SourceInventoryDiscoverer).items():
            candidate = (
                attribute.__func__
                if isinstance(attribute, (classmethod, staticmethod))
                else attribute
            )
            if inspect.isfunction(candidate):
                with self.subTest(method=name):
                    self.assertEqual(candidate.__module__, _PUBLIC_MODULE)

    def test_function_and_class_facades_return_equal_picklable_inventories(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_fixture(root)
            revision = _revision(clean=False)
            function_entries = facade.discover_source_inventory(root, revision)
            class_entries = facade.SourceInventoryDiscoverer().discover(root, revision)

        self.assertEqual(function_entries, class_entries)
        self.assertEqual(pickle.loads(pickle.dumps(function_entries)), function_entries)
        self.assertEqual(
            list(function_entries),
            sorted(
                function_entries,
                key=lambda item: (item.category.value, str(item.path)),
            ),
        )


class PythonAnchorTests(unittest.TestCase):
    def test_imports_comments_and_embedded_code_are_not_declarations(self) -> None:
        payload = b'''
from enum import Enum
import enum as _enum
# class Comment:
example = """def pretend(): ...
class Example:
add_library(fake ignored)
"""
raise RuntimeError("inventory must never execute source")
'''
        self.assertEqual(
            facade.SourceInventoryDiscoverer._anchors(
                "tools/demo.py", SourceCategory.SOURCE_CODE, payload
            ),
            ("File:tools/demo.py",),
        )

    def test_collects_class_method_and_nested_function_names_once(self) -> None:
        payload = """\ufeffclass Worker:
    @decorator
    async def work(self):
        def inner(): ...
        return inner()

class Résultat(Worker):
    def work(self): ...
"""
        self.assertEqual(
            facade.SourceInventoryDiscoverer._anchors(
                "tools/worker.py", SourceCategory.SOURCE_CODE, payload.encode()
            ),
            (
                "File:tools/worker.py",
                "Symbol:Résultat",
                "Symbol:Worker",
                "Symbol:inner",
                "Symbol:work",
            ),
        )

    def test_tracks_declarations_inside_handlers_and_match_cases(self) -> None:
        payload = b"""
try:
    match value:
        case None:
            class Missing: ...
except LookupError:
    def recover(): ...
"""
        self.assertEqual(
            facade.SourceInventoryDiscoverer._anchors(
                "tests/sample.py", SourceCategory.TEST, payload
            ),
            ("File:tests/sample.py", "Symbol:Missing", "Symbol:recover"),
        )

    def test_invalid_python_stops_inventory_with_source_context(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_fixture(root)
            path = "frontend/broken.py"
            (root / path).write_text("def incomplete(\n", encoding="utf-8")
            with self.assertRaises(facade.InventoryError) as captured:
                facade.discover_source_inventory(root, _revision(clean=False))
            self.assertEqual(captured.exception.path, path)
            self.assertEqual(captured.exception.code, "INV-PYTHON-PARSE")
            self.assertEqual(captured.exception.operation, "parse-python-source")
            self.assertIsInstance(captured.exception.__cause__, SyntaxError)


class InventoryFacadeSafetyTests(unittest.TestCase):
    def test_sibling_sources_share_parent_opens_and_keep_distinct_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_fixture(root)
            folder = root / "frontend" / "siblings"
            folder.mkdir()
            expected = {}
            for name in ("alpha", "beta", "gamma"):
                payload = f"class {name} {{}};\n".encode()
                (folder / f"{name}.cpp").write_bytes(payload)
                expected[f"frontend/siblings/{name}.cpp"] = hashlib.sha256(payload).hexdigest()

            with mock.patch.object(os, "open", wraps=os.open) as observed:
                entries = facade.discover_source_inventory(root, _revision(clean=False))

        actual = {str(item.path): item.content_hash for item in entries if item.path in expected}
        self.assertEqual(actual, expected)
        # One handle enumerates entries and one independently verifies their parent.
        self.assertEqual(sum(call.args[0] == "siblings" for call in observed.call_args_list), 2)

    def test_symbols_remain_line_local_and_case_ids_keep_both_sources(self) -> None:
        anchors = facade.SourceInventoryDiscoverer._anchors
        source = "class First; struct Second; class First;\r\nfn\u2028Missing\nMaCro (Demo)\n"
        self.assertEqual(
            anchors("test.nb", SourceCategory.SOURCE_CODE, source.encode()),
            ("File:test.nb", "Symbol:Demo", "Symbol:First", "Symbol:Second"),
        )
        case = "tests/cases/test/TST-001-sample/case.toml"
        self.assertEqual(
            anchors(case, SourceCategory.TEST, b"  id = 'TST-002-other'\n"),
            ("CaseId:TST-001-sample", "CaseId:TST-002-other", f"File:{case}", "ManifestKey:id"),
        )

    def test_large_source_keeps_full_hash_while_bounding_anchor_payload(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_fixture(root)
            payload = b"x" * (facade.MAX_ADAPTER_BYTES + 1)
            (root / "README.md").write_bytes(payload)
            entries = facade.discover_source_inventory(root, _revision(clean=False))

        readme = next(item for item in entries if item.path == "README.md")
        self.assertTrue(readme.inspected)
        self.assertIs(readme.execution_state, ExecutionState.NOT_RUN)
        self.assertEqual(readme.content_hash, hashlib.sha256(payload).hexdigest())
        self.assertEqual(readme.stable_anchors, ("File:README.md",))

    def test_symlink_target_is_hashed_without_following_external_content(self) -> None:
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            outside_root = Path(outside)
            _write_fixture(root)
            (outside_root / "secret.nb").write_text(
                "fn outside_secret() -> Void {}\n", encoding="utf-8"
            )
            link = root / "examples" / "outside-link"
            try:
                link.symlink_to(outside_root, target_is_directory=True)
            except (NotImplementedError, OSError) as error:
                self.skipTest(f"symbolic links unavailable: {error}")
            entries = facade.discover_source_inventory(root, _revision(clean=False))

        linked = next(item for item in entries if item.path == "examples/outside-link")
        self.assertFalse(linked.inspected)
        self.assertIs(linked.execution_state, ExecutionState.NOT_RUN)
        self.assertEqual(
            linked.content_hash,
            hashlib.sha256(str(outside_root).encode()).hexdigest(),
        )
        self.assertFalse(any("secret.nb" in str(item.path) for item in entries))

    def test_file_identity_drift_retains_structured_failure_context(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
            flags = (
                os.O_RDONLY
                | getattr(os, "O_CLOEXEC", 0)
                | getattr(os, "O_DIRECTORY", 0)
            )
            root_fd = os.open(root, flags)
            try:
                with mock.patch.object(
                    inventory_discovery,
                    "stat_identity",
                    side_effect=((1,), (1,), (1,), (2,)),
                ), self.assertRaises(facade.InventoryError) as captured:
                    facade.SourceInventoryDiscoverer._read_regular(
                        root_fd, "README.md", "README.md"
                    )
            finally:
                os.close(root_fd)

        self.assertEqual(captured.exception.code, "INV-CONTENT-DRIFT")
        self.assertEqual(captured.exception.operation, "read-file")
        self.assertEqual(captured.exception.path, "README.md")

    def test_revision_origin_and_explicit_exclusions_remain_bound_to_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_fixture(root)
            revision = replace(
                _revision(clean=False),
                excluded_paths=(
                    ExcludedPath(
                        path="examples",
                        reason="fixture assessment output boundary",
                        rule_version="fixture-v1",
                    ),
                ),
            )
            required = facade.REQUIRED_SOURCE_CATEGORIES - {SourceCategory.EXAMPLE}
            entries = facade.discover_source_inventory(
                root,
                revision,
                required_categories=required,
            )

        self.assertFalse(any(str(item.path).startswith("examples/") for item in entries))
        self.assertTrue(
            all(item.revision_origin is RevisionOrigin.CURRENT_WORKTREE for item in entries)
        )

    def test_missing_required_category_retains_error_code_operation_and_payload(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_fixture(root, omit="ROADMAP.md")
            with self.assertRaises(facade.InventoryError) as captured:
                facade.discover_source_inventory(root, _revision(clean=False))

        self.assertEqual(captured.exception.code, "INV-REQUIRED-CATEGORY-MISSING")
        self.assertEqual(
            captured.exception.operation,
            "validate-required-categories",
        )
        self.assertIsNone(captured.exception.path)
        self.assertEqual(captured.exception.missing_categories, (SourceCategory.ROADMAP,))
        self.assertEqual(
            captured.exception.to_dict()["missingCategories"],
            ["Roadmap"],
        )


if __name__ == "__main__":
    unittest.main()
