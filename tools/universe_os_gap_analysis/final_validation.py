"""Stable public facade for final published-artifact validation."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from .catalog import NON_ADDITIVE_MATURITY_STATEMENT
from .final_validation_artifacts import (
    check_manifest_digests as _check_manifest_digests,
    check_revision_binding as _check_revision_binding,
    check_schema as _check_schema,
    check_self_validation as _check_self_validation,
    load_artifacts as _load_artifacts,
    parse_json as _parse_json,
)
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
    FinalFinding,
    FinalValidationResult,
    FindingSink as _FindingSink,
    REQUIRED_ARTIFACTS,
)
from .final_validation_report import (
    check_markdown as _check_markdown,
    check_requirement_coverage as _check_requirement_coverage,
    check_status_and_wording as _check_status_and_wording,
    check_trust_assumptions as _check_trust_assumptions,
)
from .final_validation_tables import check_table_parity as _check_table_parity
from .json_renderer import (
    ASSESSMENT_JSON_ARTIFACT_NAME,
    ASSESSMENT_SCHEMA_ARTIFACT_NAME,
)
from .manifest import MANIFEST_ARTIFACT_NAME, artifact_digest
from .markdown_renderer import ARTIFACT_NAME as MARKDOWN_ARTIFACT_NAME
from .table_renderer import (
    CAPABILITY_MATRIX_COLUMNS,
    CAPABILITY_MATRIX_CSV,
    CAPABILITY_MATRIX_JSON,
    GAP_REGISTER_COLUMNS,
    GAP_REGISTER_CSV,
    GAP_REGISTER_JSON,
)


def validate_final_report(artifacts_dir: str | Path) -> FinalValidationResult:
    """Fail closed unless the entire published artifact set is trustworthy."""

    directory = Path(artifacts_dir)
    sink = _FindingSink()
    raw = _load_artifacts(directory, sink)
    if any(name not in raw for name in REQUIRED_ARTIFACTS):
        return sink.result()

    document = _parse_json(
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
    markdown = raw[MARKDOWN_ARTIFACT_NAME].decode("utf-8", errors="replace")

    if document is not None and schema is not None:
        _check_schema(document, schema, sink)

    model: Mapping[str, Any] | None = None
    if isinstance(document, Mapping):
        candidate = document.get("assessment")
        if isinstance(candidate, Mapping):
            model = candidate
        else:
            sink.add(
                FV_ARTIFACT_CORRUPT,
                ("14.1",),
                (ASSESSMENT_JSON_ARTIFACT_NAME,),
                "assessment.json has no embedded canonical model",
            )

    if model is not None:
        _check_self_validation(document, sink)
        _check_table_parity(model, matrix_json, gaps_json, raw, sink)
        _check_markdown(model, markdown, sink)
        _check_status_and_wording(model, markdown, sink)
        _check_trust_assumptions(model, sink)
        _check_requirement_coverage(model, markdown, sink)
        _check_revision_binding(model, manifest, sink)

    _check_manifest_digests(manifest, raw, sink)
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
