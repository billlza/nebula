"""Deterministic serialization shared by assessment components."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime
from enum import Enum
from functools import lru_cache
from typing import Any


def _unique_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def _finite_number(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("non-finite JSON number")
    return number


def load_json_document(content: bytes) -> Any:
    """Read UTF-8 JSON without silently discarding duplicate fields or accepting infinities."""

    return JsonDocumentDecoder().decode(content)


class JsonDocumentDecoder:
    """One strict JSON decoder per input, reusable across independent records."""

    def __init__(self) -> None:
        self._decoder = json.JSONDecoder(
            object_pairs_hook=_unique_members,
            parse_constant=_finite_number,
            parse_float=_finite_number,
        )

    def decode(self, content: bytes | str) -> object:
        # UTF-8 decoding already excludes raw surrogates. Callers passing
        # Python strings directly do not have that guarantee.
        if isinstance(content, str):
            text = content
            check_literals = not text.isascii()
        else:
            text = content.decode("utf-8")
            check_literals = False
        value: object = self._decoder.decode(text)
        # An escaped lone surrogate can survive JSON decoding but prevent the
        # inventory or report from being serialized as UTF-8. Inspect decoded
        # strings so valid pairs and literal backslashes remain unambiguous.
        if check_literals or ("\\" in text and ("\\ud" in text or "\\uD" in text)):
            _check_unicode(value)
        return value


def _check_unicode(value: object) -> None:
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if not item.isascii():
                item.encode("utf-8")
        elif isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def to_primitive(value: Any) -> Any:
    """Convert typed model values to deterministic JSON-compatible values."""

    if isinstance(value, Enum):
        return to_primitive(value.value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("serialized datetime must be timezone-aware")
        utc_value = value.astimezone(UTC)
        return utc_value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("serialized float must be finite")
        return value
    if is_dataclass(value) and not isinstance(value, type):
        result: dict[str, Any] = {}
        for model_field in fields(value):
            key = model_field.metadata.get("json_name", _snake_to_camel(model_field.name))
            result[key] = to_primitive(getattr(value, model_field.name))
        return result
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("serialized mapping keys must be strings")
        return {key: to_primitive(value[key]) for key in sorted(value)}
    if isinstance(value, (set, frozenset)):
        primitive_values = [to_primitive(item) for item in value]
        return sorted(primitive_values, key=_canonical_sort_key)
    if isinstance(value, (tuple, list)):
        return [to_primitive(item) for item in value]
    raise TypeError(f"unsupported serialization type: {type(value).__name__}")


def stable_json_dumps(value: Any, *, indent: int | None = None) -> str:
    """Serialize a value as canonical UTF-8 JSON with one trailing newline."""

    if indent is not None and (not isinstance(indent, int) or isinstance(indent, bool) or indent < 0):
        raise ValueError("indent must be a non-negative integer or None")
    separators = (",", ":") if indent is None else None
    return (
        json.dumps(
            to_primitive(value),
            allow_nan=False,
            ensure_ascii=False,
            indent=indent,
            separators=separators,
            sort_keys=True,
        )
        + "\n"
    )


def stable_json_bytes(value: Any, *, indent: int | None = None) -> bytes:
    """Return the stable JSON representation encoded as UTF-8."""

    return stable_json_dumps(value, indent=indent).encode("utf-8")


def _canonical_sort_key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


# Only dataclass field names are cached. Bound the number of entries for
# callers that serialize dynamically declared model types.
@lru_cache(maxsize=512)
def _snake_to_camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in tail)
