"""Public constants and structured errors for repository inventory discovery."""

from __future__ import annotations

from typing import Iterable

from .models import SourceCategory
from .public_api_compat import bind_public_type

_PUBLIC_MODULE = f"{__package__}.inventory"

MAX_ADAPTER_BYTES = 2 * 1024 * 1024

REQUIRED_SOURCE_CATEGORIES = frozenset(
    {
        SourceCategory.SOURCE_CODE,
        SourceCategory.README,
        SourceCategory.ROADMAP,
        SourceCategory.CHANGELOG,
        SourceCategory.RELEASE_NOTES,
        SourceCategory.SPECIFICATION,
        SourceCategory.RFC,
        SourceCategory.TEST,
        SourceCategory.BUILD_CONFIGURATION,
        SourceCategory.CI_WORKFLOW,
        SourceCategory.RELEASE_WORKFLOW,
        SourceCategory.RUNTIME,
        SourceCategory.STANDARD_LIBRARY,
        SourceCategory.OFFICIAL_PACKAGE,
        SourceCategory.EXAMPLE,
        SourceCategory.UNIVERSE_OS_DOCUMENT,
        SourceCategory.GATE_REGISTRY,
    }
)


class InventoryError(RuntimeError):
    """Structured INV-* failure; partial inventories are never returned."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        operation: str,
        path: str | None = None,
        missing_categories: Iterable[SourceCategory] = (),
    ) -> None:
        if not code.startswith("INV-"):
            raise ValueError("inventory error codes must start with INV-")
        super().__init__(message)
        self.code = code
        self.message = message
        self.operation = operation
        self.path = path
        self.missing_categories = tuple(
            sorted(set(missing_categories), key=lambda item: item.value)
        )

    def to_dict(self) -> dict[str, object]:
        result: dict[str, object] = {
            "code": self.code,
            "message": self.message,
            "operation": self.operation,
        }
        if self.path is not None:
            result["path"] = self.path
        if self.missing_categories:
            result["missingCategories"] = [
                item.value for item in self.missing_categories
            ]
        return result


bind_public_type(InventoryError, _PUBLIC_MODULE)


__all__ = ["InventoryError", "MAX_ADAPTER_BYTES", "REQUIRED_SOURCE_CATEGORIES"]
