from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from check_module_size import (
    MAXIMUM_LOGICAL_LINES,
    PolicyError,
    SOURCE_ROOTS,
    check_repository,
    logical_line_count,
)


class ModuleSizePolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.repo_root = Path(self._temporary_directory.name)
        (self.repo_root / "src").mkdir()

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _write(self, relative_path: str, lines: list[str]) -> Path:
        path = self.repo_root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def _policy(self, legacy_files: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "maximum_logical_lines": MAXIMUM_LOGICAL_LINES,
            "excluded_paths": [],
            "legacy_files": legacy_files or [],
        }

    def _check(self, policy: dict[str, Any]) -> list[str]:
        return check_repository(
            self.repo_root,
            policy,
            source_roots=("src",),
            root_source_files=(),
            exclusions={},
        )

    @staticmethod
    def _code_lines(count: int) -> list[str]:
        return [f"int value_{index} = {index};" for index in range(count)]

    def test_file_at_limit_passes_without_legacy_entry(self) -> None:
        self._write("src/at_limit.cpp", self._code_lines(MAXIMUM_LOGICAL_LINES))
        self.assertEqual(self._check(self._policy()), [])

    def test_cmake_modules_are_inside_the_closed_source_roots(self) -> None:
        self.assertIn("cmake", SOURCE_ROOTS)

    def test_new_file_over_limit_is_rejected(self) -> None:
        self._write("src/too_large.cpp", self._code_lines(MAXIMUM_LOGICAL_LINES + 1))
        errors = self._check(self._policy())
        self.assertEqual(len(errors), 1)
        self.assertIn("exceeds 400", errors[0])

    def test_new_toml_orchestration_over_limit_is_rejected(self) -> None:
        lines = [f"step_{index} = {index}" for index in range(MAXIMUM_LOGICAL_LINES + 1)]
        self._write("src/case.toml", lines)
        errors = self._check(self._policy())
        self.assertEqual(len(errors), 1)
        self.assertIn("src/case.toml: 401 logical lines exceeds 400", errors[0])

    def test_legacy_file_growth_is_rejected(self) -> None:
        self._write("src/legacy.cpp", self._code_lines(402))
        policy = self._policy(
            [{"path": "src/legacy.cpp", "maximum_logical_lines": 401}]
        )
        self.assertIn("grew from legacy maximum 401 to 402", self._check(policy)[0])

    def test_reduced_legacy_file_must_tighten_its_limit(self) -> None:
        self._write("src/legacy.cpp", self._code_lines(405))
        policy = self._policy(
            [{"path": "src/legacy.cpp", "maximum_logical_lines": 410}]
        )
        self.assertIn("lower its legacy maximum", self._check(policy)[0])

    def test_legacy_entry_must_be_removed_after_reaching_limit(self) -> None:
        self._write("src/legacy.cpp", self._code_lines(MAXIMUM_LOGICAL_LINES))
        policy = self._policy(
            [{"path": "src/legacy.cpp", "maximum_logical_lines": 401}]
        )
        self.assertIn("remove its legacy policy entry", self._check(policy)[0])

    def test_comments_and_blank_lines_do_not_count_but_strings_do(self) -> None:
        cpp = self._write(
            "src/comments.hpp",
            [
                "",
                "// comment",
                "/* block comment",
                " * still a comment",
                " */",
                "int answer = 42; // trailing comment",
                'const char *url = "https://example.invalid/a/*b*/";',
                'auto text = R"TAG(',
                "// raw string content",
                "/* raw string content */",
                ')TAG";',
            ],
        )
        nebula = self._write(
            "src/comments.nb",
            [
                "// comment",
                "/* another comment */",
                'let url = "https://example.invalid/path"',
                'let marker = "/* text, not a comment */" // trailing comment',
            ],
        )
        python = self._write(
            "src/comments.py",
            [
                "# comment",
                "value = 1  # trailing comment",
                'text = """first',
                "# string content",
                'third"""',
            ],
        )
        self.assertEqual(logical_line_count(cpp, "src/comments.hpp"), 6)
        self.assertEqual(logical_line_count(nebula, "src/comments.nb"), 2)
        self.assertEqual(logical_line_count(python, "src/comments.py"), 4)

    def test_language_specific_multiline_strings_preserve_comment_markers(self) -> None:
        fixtures = {
            "src/raw.rs": [
                'let text = r##"',
                "// raw Rust data",
                "/* raw Rust data */",
                '"##;',
            ],
            "src/triple.swift": [
                'let text = """',
                "// Swift string data",
                "/* Swift string data */",
                '"""',
            ],
            "src/raw_triple.swift": [
                'let text = #"""',
                "// raw Swift string data",
                "/* raw Swift string data */",
                '"""#',
            ],
            "src/template.ts": [
                "const text = `",
                "// TypeScript template data",
                "/* TypeScript template data */",
                "`;",
            ],
            "src/multiline.nb": [
                'let text = "first',
                "// Nebula string data",
                "/* Nebula string data */",
                'last"',
            ],
        }
        for relative_path, lines in fixtures.items():
            with self.subTest(relative_path=relative_path):
                path = self._write(relative_path, lines)
                self.assertEqual(logical_line_count(path, relative_path), 4)

    def test_language_specific_escape_and_nested_comment_edges(self) -> None:
        swift = self._write(
            "src/ordinary.swift",
            [
                'let url = "https://example.invalid/a/*b*/"',
                "let value = 1 // trailing comment",
            ],
        )
        rust = self._write(
            "src/nested.rs",
            [
                "/* outer comment",
                "/* nested comment */",
                "still outer */",
                "let value = 1;",
            ],
        )
        typescript = self._write(
            "src/escaped.ts",
            [
                "const text = `",
                r"\` // escaped backtick remains string data",
                "/* template string data */",
                "`;",
            ],
        )
        self.assertEqual(logical_line_count(swift, "src/ordinary.swift"), 2)
        self.assertEqual(logical_line_count(rust, "src/nested.rs"), 1)
        self.assertEqual(logical_line_count(typescript, "src/escaped.ts"), 4)

    def test_toml_comments_and_multiline_embedded_scripts_are_counted(self) -> None:
        path = self._write(
            "src/case.toml",
            [
                "# manifest comment",
                'title = "# value, not a comment"',
                'script = """',
                "# embedded shell data",
                "// embedded source data",
                '""" # trailing comment',
                "literal = '''",
                "# literal string data",
                "'''",
            ],
        )
        self.assertEqual(logical_line_count(path, "src/case.toml"), 8)

    def test_policy_schema_rejects_unknown_keys(self) -> None:
        self._write("src/normal.cpp", ["int value = 1;"])
        top_level = self._policy()
        top_level["ignored_directories"] = ["src"]
        with self.assertRaisesRegex(PolicyError, "unknown keys"):
            self._check(top_level)

        nested = self._policy(
            [{"path": "src/normal.cpp", "maximum_logical_lines": 401, "owner": "nobody"}]
        )
        with self.assertRaisesRegex(PolicyError, "must contain only"):
            self._check(nested)

    def test_duplicate_and_missing_legacy_entries_are_rejected(self) -> None:
        self._write("src/legacy.cpp", self._code_lines(401))
        duplicate = self._policy(
            [
                {"path": "src/legacy.cpp", "maximum_logical_lines": 401},
                {"path": "src/legacy.cpp", "maximum_logical_lines": 401},
            ]
        )
        with self.assertRaisesRegex(PolicyError, "duplicate legacy file"):
            self._check(duplicate)

        missing = self._policy(
            [{"path": "src/missing.cpp", "maximum_logical_lines": 401}]
        )
        self.assertIn("legacy policy entry is missing", self._check(missing)[0])

    def test_policy_cannot_add_an_unreviewed_exclusion(self) -> None:
        self._write("src/normal.cpp", ["int value = 1;"])
        policy = self._policy()
        policy["excluded_paths"] = [{"path": "src", "reason": "skip it"}]
        with self.assertRaisesRegex(PolicyError, "reviewed exclusions"):
            self._check(policy)

    def test_source_file_outside_closed_roots_is_rejected(self) -> None:
        subprocess.run(
            ["git", "init", "-q", str(self.repo_root)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._write("new_source_root/large.cpp", self._code_lines(401))
        with self.assertRaisesRegex(PolicyError, "outside the closed source roots"):
            self._check(self._policy())


if __name__ == "__main__":
    unittest.main()
