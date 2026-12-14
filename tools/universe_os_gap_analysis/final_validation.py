"""Stable public facade for final published-artifact validation."""

from __future__ import annotations

# Keep the original dataclasses imports visible to static type checkers.
import csv
import io
import json
import re
import typing as _typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jsonschema as _jsonschema
import jsonschema.exceptions as _schema_errors

from . import catalog as _catalog
from . import manifest as _manifest
from . import table_renderer as _table_renderer
from .final_validation_artifacts import (
    check_manifest_digests as _check_manifest_digests,
)
from .final_validation_artifacts import (
    check_revision_binding as _check_revision_binding,
)
from .final_validation_artifacts import check_schema as _check_schema
from .final_validation_artifacts import check_self_validation as _check_self_validation
from .final_validation_artifacts import load_artifacts as _load_artifacts
from .final_validation_artifacts import parse_json as _parse_json
from .final_validation_contract import (
    FV_ARTIFACT_CORRUPT,
    FV_ARTIFACT_MISSING,
    FV_DIGEST_MISMATCH,
    FV_DIGEST_SIZE_MISMATCH,
    FV_MANIFEST_SELF_DIGEST,
    FV_MANIFEST_UNKNOWN_ARTIFACT,
    FV_MD_ANCHOR_MISSING,
    FV_MD_OS_CLAIM_EXPANSION,
    FV_MD_REFERENCE_UNRESOLVED,
    FV_MD_SECTION_MISSING,
    FV_MD_STATEMENT_MISSING,
    FV_MODEL_NOT_VALID,
    FV_REQUIREMENT_COVERAGE,
    FV_REVISION_MISMATCH,
    FV_SCHEMA_INVALID,
    FV_SCHEMA_VALIDATION,
    FV_SUBSTRATE_NONZERO,
    FV_TABLE_COUNT,
    FV_TABLE_CSV_JSON_MISMATCH,
    FV_TABLE_DUPLICATE_ROW,
    FV_TABLE_FOREIGN_REFERENCE,
    FV_TABLE_FOREIGN_ROW,
    FV_TABLE_MISSING_ROW,
    FV_TRUST_ASSUMPTIONS_MISSING,
    REQUIRED_ARTIFACTS,
    FinalFinding,
    FinalValidationResult,
)
from .final_validation_contract import FindingSink as _FindingSink
from .final_validation_report import check_markdown as _check_markdown
from .final_validation_report import (
    check_requirement_coverage as _check_requirement_coverage,
)
from .final_validation_report import (
    check_status_and_wording as _check_status_and_wording,
)
from .final_validation_report import check_trust_assumptions as _check_trust_assumptions
from .final_validation_tables import check_table_parity as _check_table_parity
from .json_renderer import (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
)
from .manifest import MANIFEST_ARTIFACT_NAME
from .markdown_renderer import ARTIFACT_NAME as MARKDOWN_ARTIFACT_NAME
from .table_renderer import CAPABILITY_MATRIX_JSON, GAP_REGISTER_JSON

# Direct imports retain these names outside the curated __all__ list.
Draft202012Validator = _jsonschema.Draft202012Validator
SchemaError = _schema_errors.SchemaError
Iterable = _typing.Iterable
Mapping = _typing.Mapping
Sequence = _typing.Sequence
NON_ADDITIVE_MATURITY_STATEMENT = _catalog.NON_ADDITIVE_MATURITY_STATEMENT
artifact_digest = _manifest.artifact_digest
CAPABILITY_MATRIX_COLUMNS = _table_renderer.CAPABILITY_MATRIX_COLUMNS
CAPABILITY_MATRIX_CSV = _table_renderer.CAPABILITY_MATRIX_CSV
GAP_REGISTER_COLUMNS = _table_renderer.GAP_REGISTER_COLUMNS
GAP_REGISTER_CSV = _table_renderer.GAP_REGISTER_CSV


def validate_final_report(artifacts_dir: str | Path) -> FinalValidationResult:
    """Check a complete report against its own recorded model and revision.

    This does not re-evaluate the source tree or authenticate the publisher.
    A fresh assessment re-applies today's evidence policy to current inputs.
    """

    directory = Path(artifacts_dir)
    sink = _FindingSink()
    raw = _load_artifacts(directory, sink)
    if any(name not in raw for name in REQUIRED_ARTIFACTS):
        return sink.result()

    document: dict[str, Any] | None = _parse_json(
        raw[ASSESSMENT_JSON_ARTIFACT_NAME],
        ASSESSMENT_JSON_ARTIFACT_NAME,
        sink,
    )
    schema = _parse_json(
        raw[ASSESSMENT_SCHEMA_ARTIFACT_NAME],
        ASSESSMENT_SCHEMA_ARTIFACT_NAME,
        sink,
    )
    matrix_json = _parse_json(
        raw[CAPABILITY_MATRIX_JSON], CAPABILITY_MATRIX_JSON, sink
    )
    gaps_json = _parse_json(raw[GAP_REGISTER_JSON], GAP_REGISTER_JSON, sink)
    manifest = _parse_json(
        raw[MANIFEST_ARTIFACT_NAME], MANIFEST_ARTIFACT_NAME, sink
    )
    if manifest is not None:
        _check_manifest_digests(manifest, raw, sink)
    try:
        markdown = raw[MARKDOWN_ARTIFACT_NAME].decode("utf-8")
    except UnicodeDecodeError as error:
        sink.add(
            FV_ARTIFACT_CORRUPT, ("14.1",), (MARKDOWN_ARTIFACT_NAME,), f"invalid UTF-8: {error}"
        )
        return sink.result()

    if document is None or schema is None:
        return sink.result()
    _check_schema(document, schema, sink)

    model = document.get("assessment")
    if not isinstance(model, Mapping):
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.1",),
            (ASSESSMENT_JSON_ARTIFACT_NAME,),
            "assessment.json has no embedded canonical model",
        )
        return sink.result()

    assessment = _check_self_validation(document, sink)
    if assessment is None:
        return sink.result()
    _check_table_parity(assessment, matrix_json, gaps_json, raw, sink)
    _check_markdown(assessment, markdown, sink)
    _check_status_and_wording(model, markdown, sink)
    _check_trust_assumptions(model, sink)
    _check_requirement_coverage(model, markdown, sink)
    _check_revision_binding(model, manifest, sink)
    return sink.result()


__all__ = [
    "FV_ARTIFACT_CORRUPT",
    "FV_ARTIFACT_MISSING",
    "FV_DIGEST_MISMATCH",
    "FV_DIGEST_SIZE_MISMATCH",
    "FV_MANIFEST_SELF_DIGEST",
    "FV_MANIFEST_UNKNOWN_ARTIFACT",
    "FV_MD_ANCHOR_MISSING",
    "FV_MD_OS_CLAIM_EXPANSION",
    "FV_MD_REFERENCE_UNRESOLVED",
    "FV_MD_SECTION_MISSING",
    "FV_MD_STATEMENT_MISSING",
    "FV_MODEL_NOT_VALID",
    "FV_REQUIREMENT_COVERAGE",
    "FV_REVISION_MISMATCH",
    "FV_SCHEMA_INVALID",
    "FV_SCHEMA_VALIDATION",
    "FV_SUBSTRATE_NONZERO",
    "FV_TABLE_COUNT",
    "FV_TABLE_CSV_JSON_MISMATCH",
    "FV_TABLE_DUPLICATE_ROW",
    "FV_TABLE_FOREIGN_REFERENCE",
    "FV_TABLE_FOREIGN_ROW",
    "FV_TABLE_MISSING_ROW",
    "FV_TRUST_ASSUMPTIONS_MISSING",
    "FinalFinding",
    "FinalValidationResult",
    "REQUIRED_ARTIFACTS",
    "validate_final_report",
]
