"""Composed observability, security, and reliability checklist catalog."""

from __future__ import annotations

from ._operations_specs_observability import OBSERVABILITY_CHECKLIST
from ._operations_specs_reliability import RELIABILITY_CHECKLIST
from ._operations_specs_security import SECURITY_CHECKLIST
from ._operations_types import OperationsChecklistItem


OPERATIONS_CHECKLIST: tuple[OperationsChecklistItem, ...] = (
    OBSERVABILITY_CHECKLIST + SECURITY_CHECKLIST + RELIABILITY_CHECKLIST
)


__all__ = ["OPERATIONS_CHECKLIST"]
