"""Helpers for retaining historical identities behind compatibility facades."""

from __future__ import annotations

from collections.abc import Callable
from types import FunctionType
from typing import TypeVar

_PublicType = TypeVar("_PublicType", bound=type)
_PublicFunction = TypeVar("_PublicFunction", bound=Callable[..., object])


def bind_public_type(model_type: _PublicType, module_name: str) -> _PublicType:
    """Bind a moved public type and its defined methods to its facade module."""

    model_type.__module__ = module_name
    for member in vars(model_type).values():
        candidates: tuple[object, ...]
        if isinstance(member, (classmethod, staticmethod)):
            candidates = (member.__func__,)
        elif isinstance(member, property):
            candidates = tuple(
                candidate
                for candidate in (member.fget, member.fset, member.fdel)
                if candidate is not None
            )
        else:
            candidates = (member,)
        for candidate in candidates:
            if (
                isinstance(candidate, FunctionType)
                and candidate.__qualname__.startswith(f"{model_type.__qualname__}.")
            ):
                candidate.__module__ = module_name
    return model_type


def bind_public_function(
    function: _PublicFunction, module_name: str
) -> _PublicFunction:
    """Bind a moved public function to its compatibility facade module."""

    if not isinstance(function, FunctionType):
        raise TypeError("only Python functions can be bound to a facade")
    function.__module__ = module_name
    return function


__all__ = ["bind_public_function", "bind_public_type"]
