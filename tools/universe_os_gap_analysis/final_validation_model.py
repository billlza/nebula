"""Reconstruct the versioned assessment so final checks use the real renderers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from functools import cache
from types import UnionType
from typing import Any, get_args, get_origin, get_type_hints

from .final_validation_contract import FV_MODEL_NOT_VALID, FindingSink
from .identifiers import ReferenceId, RepositoryPath, StableId
from .json_renderer import ASSESSMENT_JSON_ARTIFACT_NAME, build_reference_graph
from .models import AssessmentModel, MaturityScore
from .serialization import _snake_to_camel, to_primitive

_Reader = Callable[[object], Any]


def _require(value: object, expected: type) -> Any:
    # JSON booleans, integers and fractional numbers must stay distinct.
    if type(value) is not expected:
        raise TypeError(f"expected JSON {expected.__name__}")
    return value


@cache
def _reader(kind: Any) -> _Reader:
    """Compile readers only from local AssessmentModel field declarations.

    No input string selects a class, type annotation or constructor. The cache
    holds the fixed model schema, never a report or values from a report.
    """

    if kind in (str, bool, int):
        return lambda value: _require(value, kind)
    if kind is datetime:
        return lambda value: datetime.fromisoformat(_require(value, str))
    if kind is MaturityScore:
        return lambda value: MaturityScore(_require(value, int))
    if get_origin(kind) is tuple:
        element, marker = get_args(kind)
        if marker is not Ellipsis:
            raise TypeError("only homogeneous tuples are supported")
        read_item = _reader(element)
        return lambda value: tuple(read_item(item) for item in _require(value, list))
    if get_origin(kind) is UnionType:
        element, marker = get_args(kind)
        if marker is not type(None):
            raise TypeError("only optional model fields are supported")
        read_value = _reader(element)
        return lambda value: None if value is None else read_value(value)
    if not isinstance(kind, type):
        raise TypeError(f"unsupported assessment field type: {kind}")
    if kind in (ReferenceId, StableId, RepositoryPath) or issubclass(kind, Enum):
        return lambda value: kind(_require(value, str))
    if not is_dataclass(kind):
        raise TypeError(f"unsupported assessment field type: {kind}")

    hints = get_type_hints(kind)
    names = {
        field.name: field.metadata.get("json_name", _snake_to_camel(field.name))
        for field in fields(kind)
    }
    required = set(names.values())
    readers = tuple(
        (field.name, names[field.name], _reader(hints[field.name]))
        for field in fields(kind)
        if field.init
    )

    def read_record(value: object) -> Any:
        record = _require(value, dict)
        if record.keys() != required:
            raise ValueError(f"missing or unknown fields for {kind.__name__}")
        return kind(**{name: read(record[key]) for name, key, read in readers})

    return read_record


def check_self_validation(
    document: Mapping[str, Any], sink: FindingSink
) -> AssessmentModel | None:
    """Check the embedded validation record, not a new assessment of the repository."""

    read = _reader(AssessmentModel)
    try:
        model: AssessmentModel = read(document["assessment"])
        # Conversion to UTC can also overflow near the datetime limits.
        canonical = to_primitive(model)
    except (TypeError, ValueError, OverflowError) as error:
        sink.add(
            FV_MODEL_NOT_VALID,
            ("3.2", "9.7", "14.1"),
            (ASSESSMENT_JSON_ARTIFACT_NAME,),
            f"invalid assessment model: {error}",
        )
        return None

    # Constructors sort and normalize collections and fill derived fields.
    # A valid artifact must already be canonical before that normalization.
    if canonical != document["assessment"]:
        sink.add(FV_MODEL_NOT_VALID, ("14.1",), ("assessment",), "noncanonical model")
        return None
    validation = document.get("validation")
    if (
        not model.validation.valid
        or not isinstance(validation, Mapping)
        or validation.get("valid") is not True
        or validation != document["assessment"]["validation"]
    ):
        refs = sorted({ref for item in model.validation.findings for ref in item.requirement_refs})
        sink.add(
            FV_MODEL_NOT_VALID,
            tuple(refs) or ("9.7",),
            (ASSESSMENT_JSON_ARTIFACT_NAME,),
            "model and document must contain the same successful validation result",
        )
        return None
    if document.get("modelSchemaVersion") != model.revision.schema_version:
        sink.add(FV_MODEL_NOT_VALID, ("14.1",), ("modelSchemaVersion",), "wrong model version")
        return None
    if {item.domain_id for item in model.assessments} != {item.id for item in model.domains}:
        sink.add(FV_MODEL_NOT_VALID, ("14.2",), ("assessments",), "assessment/domain mismatch")
        return None
    if build_reference_graph(model) != document.get("referenceGraph"):
        sink.add(
            FV_MODEL_NOT_VALID,
            ("14.4", "14.7"),
            ("referenceGraph",),
            "reference graph does not match the embedded model",
        )
        return None
    return model
