"""Normalization primitives shared by canonical gap-analysis models."""

from __future__ import annotations

from collections.abc import Iterable
from enum import Enum
from typing import Any, TypeGuard, TypeVar

from .identifiers import ReferenceId, StableId, reference
from .model_enums import _PUBLIC_MODULE, MaturityScore
from .public_api_compat import bind_public_type

TEnum = TypeVar("TEnum", bound=Enum)


def _normalize_id(instance: Any) -> None:
    object.__setattr__(instance, "id", StableId(instance.id))


def _require_text(name: str, value: Any) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


def _require_enum(name: str, value: Any, enum_type: type[TEnum]) -> None:
    if not isinstance(value, enum_type):
        raise TypeError(f"{name} must be {enum_type.__name__}")


def valid_maturity_score(value: object) -> TypeGuard[int]:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and MaturityScore.ABSENT <= value <= MaturityScore.MATURE_INDEPENDENT_ECOSYSTEM
    )


def _score(value: int | MaturityScore) -> MaturityScore:
    if not valid_maturity_score(value):
        raise ValueError("maturity score must be an integer from 0 through 5")
    return MaturityScore(value)


def _references(
    values: Iterable[str | StableId], *, minimum: int = 0
) -> tuple[ReferenceId, ...]:
    normalized = tuple(sorted({reference(value) for value in values}, key=str))
    if len(normalized) < minimum:
        raise ValueError(f"expected at least {minimum} distinct references")
    return normalized


def _strings(values: Iterable[str], *, minimum: int = 0) -> tuple[str, ...]:
    normalized_values: set[str] = set()
    for value in values:
        _require_text("collection item", value)
        normalized_values.add(value)
    normalized = tuple(sorted(normalized_values))
    if len(normalized) < minimum:
        raise ValueError(f"expected at least {minimum} distinct values")
    return normalized


def _enum_values(values: Iterable[TEnum], enum_type: type[TEnum]) -> tuple[TEnum, ...]:
    normalized: set[TEnum] = set()
    for value in values:
        _require_enum("collection item", value, enum_type)
        normalized.add(value)
    return tuple(sorted(normalized, key=lambda item: str(item.value)))


def _sorted_models(values: Iterable[Any], key_name: str) -> tuple[Any, ...]:
    normalized = tuple(values)
    keys = [str(getattr(value, key_name)) for value in normalized]
    if len(keys) != len(set(keys)):
        raise ValueError(f"duplicate {key_name} in model collection")
    return tuple(sorted(normalized, key=lambda value: str(getattr(value, key_name))))


def _bind_public_types(*public_types: type[Any]) -> None:
    """Keep moved classes and their methods on the historical public path."""

    for public_type in public_types:
        bind_public_type(public_type, _PUBLIC_MODULE)


TEnum.__module__ = _PUBLIC_MODULE
for _legacy_helper in (
    _normalize_id,
    _require_text,
    _require_enum,
    _score,
    _references,
    _strings,
    _enum_values,
    _sorted_models,
):
    _legacy_helper.__module__ = _PUBLIC_MODULE
