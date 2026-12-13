"""Compatibility facade for deterministic repository source inventory discovery."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable, Iterator

from .identifiers import RepositoryPath, stable_id
from .inventory_classification import classify_source_path
from .inventory_discovery import SourceInventoryDiscoverer
from .inventory_types import (
    MAX_ADAPTER_BYTES,
    REQUIRED_SOURCE_CATEGORIES,
    InventoryError,
)
from .models import (
    AssessmentRevision,
    ExecutionState,
    RevisionOrigin,
    SourceCategory,
    SourceInventoryEntry,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "MAX_ADAPTER_BYTES", "REQUIRED_SOURCE_CATEGORIES", "AssessmentRevision",
    "ExecutionState", "InventoryError", "Iterable", "Iterator", "Path", "PurePosixPath",
    "RepositoryPath", "RevisionOrigin", "SourceCategory", "SourceInventoryDiscoverer",
    "SourceInventoryEntry", "annotations", "classify_source_path", "dataclass",
    "discover_source_inventory", "hashlib", "json", "os", "re", "stable_id", "stat",
]

# The otherwise-unused imports above preserve the original module namespace for
# callers that introspect or star-import this compatibility facade.


def discover_source_inventory(
    repo_root: Path,
    revision: AssessmentRevision,
    *,
    required_categories: Iterable[
        SourceCategory
    ] = REQUIRED_SOURCE_CATEGORIES,
) -> tuple[SourceInventoryEntry, ...]:
    """Convenience API for deterministic, fail-closed inventory discovery."""

    return SourceInventoryDiscoverer().discover(
        repo_root, revision, required_categories=required_categories
    )
