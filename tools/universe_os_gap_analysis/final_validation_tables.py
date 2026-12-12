"""Cross-check final capability and gap table projections."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from typing import Any

from .final_validation_contract import (
    FV_ARTIFACT_CORRUPT,
    FV_TABLE_COUNT,
    FV_TABLE_CSV_JSON_MISMATCH,
    FV_TABLE_DUPLICATE_ROW,
    FV_TABLE_FOREIGN_REFERENCE,
    FV_TABLE_FOREIGN_ROW,
    FV_TABLE_MISSING_ROW,
    FindingSink,
)
from .table_renderer import (
    CAPABILITY_MATRIX_CSV,
    CAPABILITY_MATRIX_JSON,
    GAP_REGISTER_CSV,
    GAP_REGISTER_JSON,
)


def _canonical_ids(model: Mapping[str, Any]) -> frozenset[str]:
    ids: set[str] = set()
    revision = model.get("revision")
    if isinstance(revision, Mapping) and revision.get("repositoryRootId"):
        ids.add(str(revision["repositoryRootId"]))
    for key in (
        "sourceInventory",
        "evidenceRecords",
        "conflicts",
        "domains",
        "gaps",
        "hardGates",
        "observedConclusions",
        "recommendations",
    ):
        for obj in model.get(key) or ():
            if isinstance(obj, Mapping) and obj.get("id") is not None:
                ids.add(str(obj["id"]))
    return frozenset(ids)


def check_table_parity(
    model: Mapping[str, Any],
    matrix_json: Any,
    gaps_json: Any,
    raw: Mapping[str, bytes],
    sink: FindingSink,
) -> None:
    canonical = _canonical_ids(model)
    domain_ids = frozenset(
        str(domain["id"])
        for domain in model.get("domains") or ()
        if isinstance(domain, Mapping)
    )
    gap_ids = frozenset(
        str(gap["id"])
        for gap in model.get("gaps") or ()
        if isinstance(gap, Mapping)
    )

    _check_one_table(
        json_doc=matrix_json,
        json_name=CAPABILITY_MATRIX_JSON,
        csv_bytes=raw.get(CAPABILITY_MATRIX_CSV),
        csv_name=CAPABILITY_MATRIX_CSV,
        key_column="domainId",
        reference_columns=(
            "evidenceRefs",
            "nextHardGate",
            "blockingDependencies",
        ),
        expected_keys=domain_ids,
        canonical=canonical,
        sink=sink,
    )
    _check_one_table(
        json_doc=gaps_json,
        json_name=GAP_REGISTER_JSON,
        csv_bytes=raw.get(GAP_REGISTER_CSV),
        csv_name=GAP_REGISTER_CSV,
        key_column="gapId",
        reference_columns=("domainIds",),
        expected_keys=gap_ids,
        canonical=canonical,
        sink=sink,
    )


def _check_one_table(
    *,
    json_doc: Any,
    json_name: str,
    csv_bytes: bytes | None,
    csv_name: str,
    key_column: str,
    reference_columns: Sequence[str],
    expected_keys: frozenset[str],
    canonical: frozenset[str],
    sink: FindingSink,
) -> None:
    rows = _table_rows(json_doc, json_name, sink)
    if rows is None:
        return

    keys = [str(row[key_column]) for row in rows if key_column in row]
    key_set = set(keys)
    if len(keys) != len(expected_keys):
        sink.add(
            FV_TABLE_COUNT,
            ("14.2",),
            (json_name,),
            f"{json_name}: {len(keys)} rows vs {len(expected_keys)} model objects",
        )

    missing = sorted(expected_keys - key_set)
    if missing:
        sink.add(FV_TABLE_MISSING_ROW, ("14.2",), (json_name, *missing))
    foreign = sorted(key_set - expected_keys)
    if foreign:
        sink.add(FV_TABLE_FOREIGN_ROW, ("14.2",), (json_name, *foreign))
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    if duplicates:
        sink.add(FV_TABLE_DUPLICATE_ROW, ("14.2",), (json_name, *duplicates))

    references: list[str] = []
    for row in rows:
        for column in reference_columns:
            value = row.get(column)
            if isinstance(value, list):
                references.extend(str(item) for item in value)
            elif value not in (None, ""):
                references.append(str(value))
    foreign_refs = sorted({ref for ref in references if ref not in canonical})
    if foreign_refs:
        sink.add(
            FV_TABLE_FOREIGN_REFERENCE,
            ("14.2", "14.7"),
            (json_name, *foreign_refs),
        )

    if csv_bytes is not None:
        csv_keys = _csv_key_set(csv_bytes, csv_name, key_column, sink)
        if csv_keys is not None and csv_keys != key_set:
            only_csv = sorted(csv_keys - key_set)
            only_json = sorted(key_set - csv_keys)
            sink.add(
                FV_TABLE_CSV_JSON_MISMATCH,
                ("14.2", "14.3"),
                (csv_name, json_name, *only_csv, *only_json),
            )


def _table_rows(
    json_doc: Any, name: str, sink: FindingSink
) -> list[dict[str, Any]] | None:
    if not isinstance(json_doc, Mapping):
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.2",),
            (name,),
            "table is not an object",
        )
        return None
    rows = json_doc.get("rows")
    if not isinstance(rows, list) or not all(
        isinstance(row, Mapping) for row in rows
    ):
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.2",),
            (name,),
            "table has no rows array",
        )
        return None
    return [dict(row) for row in rows]


def _csv_key_set(
    content: bytes, name: str, key_column: str, sink: FindingSink
) -> set[str] | None:
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8")))
        keys = {
            str(row[key_column])
            for row in reader
            if row.get(key_column) not in (None, "")
        }
    except (ValueError, UnicodeDecodeError, KeyError) as error:
        sink.add(
            FV_ARTIFACT_CORRUPT,
            ("14.2",),
            (name,),
            f"invalid CSV: {error}",
        )
        return None
    return keys


__all__ = ["check_table_parity"]
