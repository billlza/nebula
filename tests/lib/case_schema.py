from __future__ import annotations

from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from typing import Any


class CaseSchemaError(RuntimeError):
    pass


_ASSERTION_KEYS = frozenset(
    {
        "expect_stdout_contains",
        "forbid_stdout_contains",
        "expect_stdout_regex",
        "expect_diag",
        "expect_diagnostics",
        "forbid_diag",
        "forbid_diagnostics",
        "require_diag_keys",
        "must_exist",
        "must_not_exist",
    }
)

_EXECUTION_KEYS = frozenset({"command", "source", "args", "expect_rc", "timeout"})

_TOP_LEVEL_KEYS = frozenset(
    {
        "id",
        "suite",
        "description",
        "tags",
        "preconditions",
        "steps",
    }
) | _EXECUTION_KEYS | _ASSERTION_KEYS

_STEP_KEYS = frozenset({"kind", "run"}) | _EXECUTION_KEYS | _ASSERTION_KEYS

_DIAGNOSTIC_STRING_KEYS = frozenset(
    {
        "severity",
        "stage",
        "risk",
        "category",
        "code",
        "message",
        "path",
        "cause",
        "impact",
        "machine_reason",
        "machine_subreason",
        "machine_detail",
        "machine_trigger_family",
        "machine_trigger_family_detail",
        "machine_trigger_subreason",
        "machine_owner",
        "machine_owner_reason",
        "machine_owner_reason_detail",
        "caused_by_code",
        "warning_dimension",
        "warning_reason",
        "diag_id",
        "root_group",
        "warning_class",
        "caused_by",
        "derivation_reason",
    }
)

_DIAGNOSTIC_INTEGER_KEYS = frozenset(
    {"line", "col", "end_line", "end_col", "gate_weight", "derived_count"}
)

_DIAGNOSTIC_NUMBER_KEYS = frozenset({"confidence", "confidence_min", "confidence_max", "rank_score"})

_DIAGNOSTIC_BOOLEAN_KEYS = frozenset({"predictive", "confidence_is_null", "is_root"})

_DIAGNOSTIC_LIST_KEYS = frozenset({"suggestions", "related_spans"})

_DIAGNOSTIC_KEYS = (
    _DIAGNOSTIC_STRING_KEYS
    | _DIAGNOSTIC_INTEGER_KEYS
    | _DIAGNOSTIC_NUMBER_KEYS
    | _DIAGNOSTIC_BOOLEAN_KEYS
    | _DIAGNOSTIC_LIST_KEYS
)

_RELATED_SPAN_KEYS = frozenset({"path", "line", "col", "end_line", "end_col"})

_STRING_LIST_KEYS = frozenset(
    {
        "args",
        "expect_stdout_contains",
        "forbid_stdout_contains",
        "expect_stdout_regex",
        "require_diag_keys",
        "must_exist",
        "must_not_exist",
    }
)

_NONEMPTY_ASSERTION_STRING_LIST_KEYS = frozenset(
    {
        "expect_stdout_contains",
        "forbid_stdout_contains",
        "expect_stdout_regex",
        "require_diag_keys",
    }
)

_DIAGNOSTIC_ALIASES = (
    ("expect_diag", "expect_diagnostics"),
    ("forbid_diag", "forbid_diagnostics"),
)

_PRECONDITION_KEYS = frozenset(
    {"reason", "platforms", "architectures", "tools", "env"}
)
_PRECONDITION_LIST_KEYS = ("platforms", "architectures", "tools", "env")
_SUPPORTED_PLATFORMS = frozenset({"macos", "linux", "windows"})
_SUPPORTED_ARCHITECTURES = frozenset({"arm64", "x86_64"})
_TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_ENVIRONMENT_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _fail(path: Path, location: str, message: str) -> None:
    raise CaseSchemaError(f"{path}: {location}: {message}")


def _type_name(value: Any) -> str:
    return type(value).__name__


def _require_exact_type(
    path: Path,
    location: str,
    field: str,
    value: Any,
    expected: type[Any],
) -> None:
    if type(value) is not expected:
        _fail(
            path,
            location,
            f"`{field}` must be {expected.__name__}, got {_type_name(value)}",
        )


def _validate_known_keys(
    path: Path,
    location: str,
    table: dict[str, Any],
    allowed: frozenset[str],
) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        rendered = ", ".join(f"`{key}`" for key in unknown)
        noun = "field" if len(unknown) == 1 else "fields"
        _fail(path, location, f"unknown {noun}: {rendered}")


def _validate_nonempty_string(path: Path, location: str, field: str, value: Any) -> None:
    _require_exact_type(path, location, field, value, str)
    if not value.strip():
        _fail(path, location, f"`{field}` must not be empty")


def _validate_string_list(
    path: Path,
    location: str,
    field: str,
    value: Any,
    *,
    nonempty_items: bool = False,
) -> None:
    _require_exact_type(path, location, field, value, list)
    for index, item in enumerate(value):
        item_location = f"{location}.{field}[{index}]"
        _require_exact_type(path, item_location, field, item, str)
        if nonempty_items and not item:
            _fail(path, item_location, f"`{field}` entries must not be empty")


def _validate_relative_path(path: Path, location: str, field: str, value: Any) -> None:
    _require_exact_type(path, location, field, value, str)
    if not value:
        _fail(path, location, f"`{field}` must not be empty")
    if "\x00" in value:
        _fail(path, location, f"`{field}` must not contain NUL")
    if "\\" in value:
        _fail(path, location, f"`{field}` must use portable forward-slash separators")

    posix_path = PurePosixPath(value)
    windows_path = PureWindowsPath(value)
    if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.drive:
        _fail(path, location, f"`{field}` must be relative to the case sandbox")

    segments = value.split("/")
    if any(segment in {"", ".", ".."} for segment in segments):
        _fail(path, location, f"`{field}` must not contain empty or dot path segments")


def _validate_related_spans(path: Path, location: str, value: Any) -> None:
    _require_exact_type(path, location, "related_spans", value, list)
    for index, span in enumerate(value):
        span_location = f"{location}.related_spans[{index}]"
        _require_exact_type(path, span_location, "related_spans", span, dict)
        _validate_known_keys(path, span_location, span, _RELATED_SPAN_KEYS)
        missing = sorted(_RELATED_SPAN_KEYS - set(span))
        if missing:
            rendered = ", ".join(f"`{key}`" for key in missing)
            _fail(path, span_location, f"missing related-span fields: {rendered}")
        _require_exact_type(path, span_location, "path", span["path"], str)
        for field in ("line", "col", "end_line", "end_col"):
            _require_exact_type(path, span_location, field, span[field], int)


def _validate_diagnostic_specs(path: Path, location: str, field: str, value: Any) -> None:
    _require_exact_type(path, location, field, value, list)
    for index, spec in enumerate(value):
        spec_location = f"{location}.{field}[{index}]"
        _require_exact_type(path, spec_location, field, spec, dict)
        if not spec:
            _fail(path, spec_location, "diagnostic matcher must not be empty")
        _validate_known_keys(path, spec_location, spec, _DIAGNOSTIC_KEYS)
        for key, expected in spec.items():
            if key in _DIAGNOSTIC_STRING_KEYS:
                _require_exact_type(path, spec_location, key, expected, str)
            elif key in _DIAGNOSTIC_INTEGER_KEYS:
                _require_exact_type(path, spec_location, key, expected, int)
            elif key in _DIAGNOSTIC_NUMBER_KEYS:
                if type(expected) not in (int, float):
                    _fail(
                        path,
                        spec_location,
                        f"`{key}` must be int or float, got {_type_name(expected)}",
                    )
            elif key in _DIAGNOSTIC_BOOLEAN_KEYS:
                _require_exact_type(path, spec_location, key, expected, bool)
            elif key == "suggestions":
                _validate_string_list(path, spec_location, key, expected)
            elif key == "related_spans":
                _validate_related_spans(path, spec_location, expected)


def _validate_alias_conflicts(path: Path, location: str, table: dict[str, Any]) -> None:
    for primary, alias in _DIAGNOSTIC_ALIASES:
        if primary in table and alias in table:
            _fail(
                path,
                location,
                f"diagnostic assertion aliases conflict: `{primary}` and `{alias}`",
            )


def _validate_preconditions(path: Path, value: Any) -> None:
    location = "top-level.preconditions"
    _require_exact_type(path, location, "preconditions", value, dict)
    _validate_known_keys(path, location, value, _PRECONDITION_KEYS)

    if "reason" not in value:
        _fail(path, location, "missing required field: `reason`")
    _validate_nonempty_string(path, location, "reason", value["reason"])

    declared_conditions = [field for field in _PRECONDITION_LIST_KEYS if field in value]
    if not declared_conditions:
        _fail(
            path,
            location,
            "at least one of `platforms`, `architectures`, `tools`, or `env` is required",
        )

    for field in declared_conditions:
        entries = value[field]
        _validate_string_list(path, location, field, entries, nonempty_items=True)
        if not entries:
            _fail(path, location, f"`{field}` must be a non-empty list")
        if len(set(entries)) != len(entries):
            _fail(path, location, f"`{field}` must not contain duplicates")

    for platform in value.get("platforms", []):
        if platform not in _SUPPORTED_PLATFORMS:
            supported = ", ".join(sorted(_SUPPORTED_PLATFORMS))
            _fail(
                path,
                location,
                f"unsupported platform `{platform}`; expected one of: {supported}",
            )

    for architecture in value.get("architectures", []):
        if architecture not in _SUPPORTED_ARCHITECTURES:
            supported = ", ".join(sorted(_SUPPORTED_ARCHITECTURES))
            _fail(
                path,
                location,
                f"unsupported architecture `{architecture}`; expected one of: {supported}",
            )

    for tool in value.get("tools", []):
        if _TOOL_NAME_RE.fullmatch(tool) is None:
            _fail(path, location, f"invalid executable name in `tools`: `{tool}`")

    for environment_name in value.get("env", []):
        if _ENVIRONMENT_NAME_RE.fullmatch(environment_name) is None:
            _fail(
                path,
                location,
                f"invalid environment variable name in `env`: `{environment_name}`",
            )


def _validate_execution_and_assertion_fields(
    path: Path,
    location: str,
    table: dict[str, Any],
) -> None:
    _validate_alias_conflicts(path, location, table)

    for field in ("command",):
        if field in table:
            _validate_nonempty_string(path, location, field, table[field])
    if "source" in table:
        _validate_relative_path(path, location, "source", table["source"])

    for field in _STRING_LIST_KEYS:
        if field not in table:
            continue
        _validate_string_list(
            path,
            location,
            field,
            table[field],
            nonempty_items=field in _NONEMPTY_ASSERTION_STRING_LIST_KEYS,
        )

    for field in ("must_exist", "must_not_exist"):
        if field not in table:
            continue
        for index, value in enumerate(table[field]):
            _validate_relative_path(path, f"{location}.{field}[{index}]", field, value)

    for field in ("expect_rc", "timeout"):
        if field in table:
            _require_exact_type(path, location, field, table[field], int)
    if "timeout" in table and table["timeout"] <= 0:
        _fail(path, location, "`timeout` must be greater than zero")

    for primary, alias in _DIAGNOSTIC_ALIASES:
        if primary in table:
            _validate_diagnostic_specs(path, location, primary, table[primary])
        elif alias in table:
            _validate_diagnostic_specs(path, location, alias, table[alias])


def _validate_step(path: Path, index: int, step: Any) -> None:
    location = f"steps[{index}]"
    _require_exact_type(path, location, "step", step, dict)
    _validate_known_keys(path, location, step, _STEP_KEYS)
    _validate_execution_and_assertion_fields(path, location, step)

    if "kind" in step:
        _validate_nonempty_string(path, location, "kind", step["kind"])
    if "run" in step:
        _validate_nonempty_string(path, location, "run", step["run"])


def validate_case_manifest(path: Path, raw: dict[str, Any]) -> None:
    """Validate one parsed case.toml before defaults or normalization are applied."""

    _require_exact_type(path, "top-level", "manifest", raw, dict)
    _validate_known_keys(path, "top-level", raw, _TOP_LEVEL_KEYS)

    for required in ("id", "suite"):
        if required not in raw:
            _fail(path, "top-level", f"missing required field: `{required}`")
        _validate_nonempty_string(path, "top-level", required, raw[required])

    if "description" in raw:
        _require_exact_type(path, "top-level", "description", raw["description"], str)
    if "tags" in raw:
        _validate_string_list(path, "top-level", "tags", raw["tags"], nonempty_items=True)
    if "preconditions" in raw:
        _validate_preconditions(path, raw["preconditions"])

    _validate_execution_and_assertion_fields(path, "top-level", raw)

    if "steps" in raw:
        steps = raw["steps"]
        _require_exact_type(path, "top-level", "steps", steps, list)
        if not steps:
            _fail(path, "top-level", "`steps` must be a non-empty list")
        for index, step in enumerate(steps):
            _validate_step(path, index, step)
