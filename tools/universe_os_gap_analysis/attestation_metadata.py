"""Collect field names from in-toto JSON Lines without retaining the documents."""

from __future__ import annotations

from io import BytesIO

from .inventory_types import InventoryError
from .serialization import JsonDocumentDecoder


def attestation_fields(path: str, payload: bytes) -> tuple[str, ...]:
    """Require one object per physical line of a nonempty UTF-8 bundle."""

    if not payload:
        raise InventoryError(
            "INV-ARTIFACT-METADATA-SCHEMA",
            "attestation JSONL must contain one or more JSON objects",
            operation="validate-attestation-metadata",
            path=path,
        )

    fields: set[str] = set()
    decoder = JsonDocumentDecoder()
    # Only LF separates records. str.splitlines() would also split JSON strings
    # containing characters like U+2028, and materialize the entire line list.
    with BytesIO(payload) as lines:
        for number, line in enumerate(lines, start=1):
            operation = f"parse-attestation-line-{number}"
            try:
                record = decoder.decode(line)
            except UnicodeDecodeError as error:
                raise InventoryError(
                    "INV-ARTIFACT-METADATA-DECODE",
                    "attestation metadata is not valid UTF-8",
                    operation=operation,
                    path=path,
                ) from error
            except (ValueError, RecursionError) as error:
                raise InventoryError(
                    "INV-ARTIFACT-METADATA-PARSE",
                    str(error),
                    operation=operation,
                    path=path,
                ) from error
            if not isinstance(record, dict):
                raise InventoryError(
                    "INV-ARTIFACT-METADATA-SCHEMA",
                    "each attestation line must contain a JSON object",
                    operation=operation,
                    path=path,
                )
            fields.update(record)
    return tuple(sorted(fields))
