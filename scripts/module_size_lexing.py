"""Stable logical source-line counters used by the module-size policy gate."""

from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path, PurePosixPath


PYTHON_ENDINGS = (".py",)
CPP_ENDINGS = (
    ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hpp.in", ".hxx",
    ".inc", ".m", ".mm",
)
SLASH_COMMENT_ENDINGS = (*CPP_ENDINGS, ".nb", ".rs", ".swift", ".ts")
HASH_COMMENT_ENDINGS = (
    ".cmake", ".cmake.in", ".ps1", ".rb", ".rb.in", ".sh", ".yaml", ".yml",
)
TOML_ENDINGS = (".toml",)
_RAW_CPP_START = re.compile(r'R"([^\s()\\]{0,16})\(')
_RAW_RUST_START = re.compile(r'r(#+)?"')
_SWIFT_TRIPLE_START = re.compile(r'(#+)?"""')
_SWIFT_RAW_START = re.compile(r'(#+)"')
_RUST_CHAR_START = re.compile(r"'(?:\\.|[^\\'])'")


class LexingError(ValueError):
    """A source file cannot be counted deterministically."""


def source_kind(relative_path: str) -> str | None:
    name = PurePosixPath(relative_path).name.lower()
    if name == "cmakelists.txt" or name.endswith(HASH_COMMENT_ENDINGS):
        return "hash"
    if name.endswith(PYTHON_ENDINGS):
        return "python"
    if name.endswith(SLASH_COMMENT_ENDINGS):
        return "slash"
    if name.endswith(TOML_ENDINGS):
        return "toml"
    return None


def _python_logical_lines(text: str, display_path: str) -> int:
    ignored = {
        tokenize.COMMENT, tokenize.DEDENT, tokenize.ENCODING, tokenize.ENDMARKER,
        tokenize.INDENT, tokenize.NEWLINE, tokenize.NL,
    }
    lines: set[int] = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type not in ignored:
                lines.update(range(token.start[0], token.end[0] + 1))
    except (IndentationError, SyntaxError, tokenize.TokenError) as exc:
        raise LexingError(f"cannot tokenize {display_path}: {exc}") from exc
    return len(lines)


def _ending_for(display_path: str, endings: tuple[str, ...]) -> str:
    name = PurePosixPath(display_path).name.lower()
    return next(ending for ending in endings if name.endswith(ending))


def _slash_literal_start(
    line: str, index: int, ending: str
) -> tuple[str, bool, bool, int] | None:
    remainder = line[index:]
    if ending in CPP_ENDINGS:
        match = _RAW_CPP_START.match(remainder)
        if match is not None:
            return ")" + match.group(1) + '"', False, True, match.end()
    if ending == ".rs":
        match = _RAW_RUST_START.match(remainder)
        if match is not None:
            hashes = match.group(1) or ""
            return '"' + hashes, False, True, match.end()
    if ending == ".swift":
        match = _SWIFT_TRIPLE_START.match(remainder)
        if match is not None:
            hashes = match.group(1) or ""
            return '"""' + hashes, not hashes, True, match.end()
        match = _SWIFT_RAW_START.match(remainder)
        if match is not None:
            hashes = match.group(1)
            return '"' + hashes, False, False, match.end()
    if ending == ".ts" and remainder.startswith("`"):
        return "`", True, True, 1

    character = line[index]
    if character == '"':
        return '"', True, ending in {".nb", ".rs"}, 1
    if character != "'":
        return None
    if ending == ".rs" and _RUST_CHAR_START.match(remainder) is not None:
        return "'", True, False, 1
    if ending in CPP_ENDINGS:
        is_digit_separator = (
            index > 0 and index + 1 < len(line)
            and line[index - 1].isdigit() and line[index + 1].isdigit()
        )
        if not is_digit_separator:
            return "'", True, False, 1
    if ending == ".ts":
        return "'", True, False, 1
    return None


def _slash_comment_logical_lines(text: str, display_path: str) -> int:
    ending = _ending_for(display_path, SLASH_COMMENT_ENDINGS)
    nested_comments = ending in {".rs", ".swift"}
    count = 0
    block_depth = 0
    literal_end: str | None = None
    literal_escapes = False
    literal_multiline = False

    for line in text.splitlines():
        has_code = literal_end is not None
        continued_literal = False
        index = 0
        while index < len(line):
            if literal_end is not None:
                has_code = True
                if literal_escapes and line[index] == "\\":
                    if index + 1 == len(line):
                        continued_literal = True
                    index += 2
                elif line.startswith(literal_end, index):
                    index += len(literal_end)
                    literal_end = None
                else:
                    index += 1
                continue

            if block_depth:
                if nested_comments and line.startswith("/*", index):
                    block_depth += 1
                    index += 2
                elif line.startswith("*/", index):
                    block_depth -= 1
                    index += 2
                else:
                    index += 1
                continue

            character = line[index]
            if character.isspace():
                index += 1
                continue
            if line.startswith("//", index):
                break
            if line.startswith("/*", index):
                block_depth = 1
                index += 2
                continue

            literal = _slash_literal_start(line, index, ending)
            if literal is not None:
                literal_end, literal_escapes, literal_multiline, consumed = literal
                has_code = True
                index += consumed
                continue
            has_code = True
            index += 1

        if has_code:
            count += 1
        if literal_end is not None and not literal_multiline and not continued_literal:
            literal_end = None

    if block_depth:
        raise LexingError(f"unterminated block comment in {display_path}")
    if literal_end is not None:
        raise LexingError(f"unterminated multi-line string in {display_path}")
    return count


def _hash_comment_logical_lines(text: str) -> int:
    count = 0
    for line in text.splitlines():
        quote: str | None = None
        escaped = False
        has_code = False
        for index, character in enumerate(line):
            if quote is not None:
                has_code = True
                if escaped:
                    escaped = False
                elif character == "\\" and quote == '"':
                    escaped = True
                elif character == quote:
                    quote = None
                continue
            if character in {'"', "'"}:
                quote = character
                has_code = True
            elif character == "#" and (index == 0 or line[index - 1].isspace()):
                break
            elif not character.isspace():
                has_code = True
        if has_code:
            count += 1
    return count


def _toml_logical_lines(text: str, display_path: str) -> int:
    count = 0
    literal_end: str | None = None
    literal_escapes = False
    literal_multiline = False
    for line in text.splitlines():
        has_code = literal_end is not None
        index = 0
        while index < len(line):
            if literal_end is not None:
                has_code = True
                if literal_escapes and line[index] == "\\":
                    index += 2
                elif line.startswith(literal_end, index):
                    index += len(literal_end)
                    literal_end = None
                else:
                    index += 1
                continue
            character = line[index]
            if character.isspace():
                index += 1
                continue
            if character == "#":
                break
            if line.startswith('"""', index) or line.startswith("'''", index):
                literal_end = line[index:index + 3]
                literal_escapes = literal_end == '"""'
                literal_multiline = True
                has_code = True
                index += 3
                continue
            if character in {'"', "'"}:
                literal_end = character
                literal_escapes = character == '"'
                literal_multiline = False
                has_code = True
                index += 1
                continue
            has_code = True
            index += 1
        if has_code:
            count += 1
        if literal_end is not None and not literal_multiline:
            literal_end = None
    if literal_end is not None:
        raise LexingError(f"unterminated multi-line TOML string in {display_path}")
    return count


def logical_line_count(path: Path, relative_path: str | None = None) -> int:
    display_path = relative_path or path.as_posix()
    kind = source_kind(display_path)
    if kind is None:
        raise LexingError(f"unsupported source file type: {display_path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise LexingError(f"cannot read {display_path} as UTF-8: {exc}") from exc
    if kind == "python":
        return _python_logical_lines(text, display_path)
    if kind == "slash":
        return _slash_comment_logical_lines(text, display_path)
    if kind == "toml":
        return _toml_logical_lines(text, display_path)
    return _hash_comment_logical_lines(text)
