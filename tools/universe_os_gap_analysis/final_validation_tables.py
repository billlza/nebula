"""Cross-check both table formats against the embedded assessment."""

from __future__ import annotations

import csv
import io
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from .final_validation_contract import (
    FV_ARTIFACT_CORRUPT,
    FV_MODEL_NOT_VALID,
    FV_TABLE_COUNT,
    FV_TABLE_CSV_JSON_MISMATCH,
    FV_TABLE_DUPLICATE_ROW,
    FV_TABLE_FOREIGN_REFERENCE,
    FV_TABLE_FOREIGN_ROW,
    FV_TABLE_MISSING_ROW,
    FindingSink,
)
from .model_builder import canonical_reference_ids
from .models import AssessmentModel
from .table_renderer import (
    CAPABILITY_MATRIX_COLUMNS,
    CAPABILITY_MATRIX_CSV,
    CAPABILITY_MATRIX_JSON,
    GAP_REGISTER_COLUMNS,
    GAP_REGISTER_CSV,
    GAP_REGISTER_JSON,
    TABLE_SCHEMA_VERSION,
    _collect_references,
    _csv_cell,
    capability_matrix_rows,
    gap_register_rows,
)


def check_table_parity(
    model: AssessmentModel,
    matrix_json: Any,
    gaps_json: Any,
    raw: Mapping[str, bytes],
    sink: FindingSink,
) -> None:
    canonical = canonical_reference_ids(model)
    _check_one_table(
        json_doc=matrix_json,
        json_name=CAPABILITY_MATRIX_JSON,
        csv_bytes=raw[CAPABILITY_MATRIX_CSV],
        csv_name=CAPABILITY_MATRIX_CSV,
        table="capabilityMatrix",
        columns=CAPABILITY_MATRIX_COLUMNS,
        reference_columns=("evidenceRefs", "nextHardGate", "blockingDependencies"),
        expected=capability_matrix_rows(model),
        canonical=canonical,
        sink=sink,
    )
    _check_one_table(
        json_doc=gaps_json,
        json_name=GAP_REGISTER_JSON,
        csv_bytes=raw[GAP_REGISTER_CSV],
        csv_name=GAP_REGISTER_CSV,
        table="gapRegister",
        columns=GAP_REGISTER_COLUMNS,
        # Historical dependencies are compared to the recorded projection.
        # Newly generated reports must also pass the current registry check.
        reference_columns=("domainIds",),
        expected=gap_register_rows(model),
        canonical=canonical,
        sink=sink,
    )


def _check_one_table(
    *,
    json_doc: Any,
    json_name: str,
    csv_bytes: bytes,
    csv_name: str,
    table: str,
    columns: Sequence[str],
    reference_columns: Sequence[str],
    expected: Sequence[Mapping[str, Any]],
    canonical: frozenset[str],
    sink: FindingSink,
) -> None:
    if not isinstance(json_doc, Mapping):
        sink.add(FV_ARTIFACT_CORRUPT, ("14.2",), (json_name,), "table is not an object")
        return
    if (
        json_doc.keys() != {"schemaVersion", "table", "columns", "rows"}
        or json_doc.get("schemaVersion") != TABLE_SCHEMA_VERSION
        or json_doc.get("table") != table
        or json_doc.get("columns") != list(columns)
    ):
        sink.add(FV_ARTIFACT_CORRUPT, ("14.2",), (json_name,), "invalid table header")
        return
    rows = json_doc.get("rows")
    key_column = columns[0]
    keys = set(columns)
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and row.keys() == keys
        for row in rows
    ):
        sink.add(FV_ARTIFACT_CORRUPT, ("14.2",), (json_name,), "invalid table rows")
        return

    try:
        ids, references = _collect_references(rows, key_column, reference_columns)
    except (TypeError, ValueError):
        sink.add(FV_ARTIFACT_CORRUPT, ("14.2",), (json_name,), "invalid identifiers")
        return
    counts = Counter(ids)
    expected_keys = {row[key_column] for row in expected}
    if len(rows) != len(expected):
        sink.add(
            FV_TABLE_COUNT,
            ("14.2",),
            (json_name,),
            f"{len(rows)} rows vs {len(expected)} model objects",
        )
    missing = sorted(expected_keys - counts.keys())
    if missing:
        sink.add(FV_TABLE_MISSING_ROW, ("14.2",), (json_name, *missing))
    foreign = sorted(counts.keys() - expected_keys)
    if foreign:
        sink.add(FV_TABLE_FOREIGN_ROW, ("14.2",), (json_name, *foreign))
    duplicates = sorted(key for key, count in counts.items() if count > 1)
    if duplicates:
        sink.add(FV_TABLE_DUPLICATE_ROW, ("14.2",), (json_name, *duplicates))

    foreign_refs = set(references) - canonical
    if foreign_refs:
        sink.add(
            FV_TABLE_FOREIGN_REFERENCE,
            ("14.2", "14.7"),
            (json_name, *sorted(foreign_refs)),
        )

    # Dictionary equality alone equates True, 1 and 1.0. The numeric and
    # boolean fields in both projections are scalars; arrays contain strings.
    if len(rows) != len(expected) or any(
        row != projected
        or any(
            type(row[column]) is not type(value)
            for column, value in projected.items()
            if isinstance(value, int)
        )
        for row, projected in zip(rows, expected, strict=True)
    ):
        sink.add(
            FV_MODEL_NOT_VALID,
            ("14.2", "14.3"),
            (json_name,),
            "table values or order differ from the embedded model",
        )
        return

    try:
        reader = csv.reader(io.StringIO(csv_bytes.decode("utf-8"), newline=""), strict=True)
        # Compare cells, not raw bytes: CSV quoting and platform line endings
        # may differ without changing the logical table.
        consistent = (
            next(reader, None) == list(columns)
            and all(
                next(reader, None) == [_csv_cell(row[column]) for column in columns]
                for row in rows
            )
            and next(reader, None) is None
        )
    except (csv.Error, ValueError) as error:
        sink.add(FV_ARTIFACT_CORRUPT, ("14.2",), (csv_name,), f"invalid CSV: {error}")
        return
    if not consistent:
        sink.add(FV_TABLE_CSV_JSON_MISMATCH, ("14.2", "14.3"), (csv_name, json_name))


__all__ = ["check_table_parity"]
