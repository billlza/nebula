from __future__ import annotations

import json
import re
from typing import Any

# A shell step may run several CLIs with different diagnostic formats. Match
# print_diagnostic's location and stage, including a possible Windows path.
_PREFLIGHT_NOTE = re.compile(
    r"^note:(?:[^\r\n]+:)?[0-9]+:[0-9]+: NBL-PR001: [^\r\n]* "
    r"\[stage=preflight(?:, [^\]\r\n]+)?\]\r?$",
    re.MULTILINE,
)


def count_budget_notes(output: str, diagnostics: list[dict[str, Any]]) -> int:
    structured = sum(d.get("code") == "NBL-PR001" for d in diagnostics)
    if "NBL-PR001" not in output:
        return structured
    return structured + sum(1 for _ in _PREFLIGHT_NOTE.finditer(output))


def _scan_json_array_segments(text: str) -> list[str]:
    out: list[str] = []
    i = 0
    n = len(text)

    while i < n:
        if text[i] != "[":
            i += 1
            continue

        start = i
        depth = 0
        in_str = False
        escaped = False
        j = i
        found = False

        while j < n:
            ch = text[j]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                    if depth == 0:
                        out.append(text[start : j + 1])
                        i = j + 1
                        found = True
                        break
            j += 1

        if not found:
            i = start + 1

    return out


def extract_diagnostics(output: str) -> list[dict[str, Any]]:
    diags: list[dict[str, Any]] = []
    for seg in _scan_json_array_segments(output):
        try:
            parsed = json.loads(seg)
        except json.JSONDecodeError:
            continue

        if not isinstance(parsed, list):
            continue
        if not parsed:
            continue

        if not all(isinstance(item, dict) for item in parsed):
            continue
        if not any("code" in item and "severity" in item for item in parsed):
            continue

        diags.extend(parsed)
    return diags
