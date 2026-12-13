"""Shared fail-closed validation primitives for repository evidence adapters."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NoReturn

from .dependency_graph import dependency_cycle
from .inventory_types import InventoryError
from .serialization import JsonDocumentDecoder


def fail(
    code: str,
    message: str,
    operation: str,
    path: str | None = None,
) -> NoReturn:
    """Raise a structured inventory error at an adapter boundary."""

    raise InventoryError(code, message, operation=operation, path=path)


def required_string(
    document: Mapping[str, object], key: str, code: str, path: str
) -> str:
    """Return a required non-empty string without coercing malformed input."""

    value = document.get(key)
    if not isinstance(value, str) or not value.strip():
        raise InventoryError(
            code,
            f"{key} must be a non-empty string",
            operation="validate-adapter-schema",
            path=path,
        )
    return value


def strict_json(text: str, code: str, operation: str, path: str) -> object:
    """Parse assessment JSON, preserving the adapter operation and input path."""

    try:
        return JsonDocumentDecoder().decode(text)
    except (ValueError, RecursionError) as error:
        raise InventoryError(code, str(error), operation=operation, path=path) from error


def reject_duplicate_values(
    values: Iterable[str],
    code: str,
    label: str,
    operation: str,
    path: str | None = None,
) -> None:
    """Reject duplicate identifiers while retaining the historical diagnostic."""

    seen: set[str] = set()
    for value in values:
        if value in seen:
            fail(code, f"duplicate {label}: {value}", operation, path)
        seen.add(value)


__all__ = [
    "dependency_cycle",
    "fail",
    "reject_duplicate_values",
    "required_string",
    "strict_json",
]
