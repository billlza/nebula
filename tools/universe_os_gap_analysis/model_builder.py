"""Canonical model builder and all-or-nothing publish transaction (Task 10.2).

This module has two responsibilities and *only* these two:

1. **Canonical model assembly.** :func:`build_assessment_model` aggregates the
   independently produced assessment inputs -- the bound revision, source
   inventory, evidence records, conflicts, six-level target model, capability
   domains, capability assessments, gaps, Hard-Gates, trust assumptions,
   non-claims, observed conclusions, and recommendations -- into the *single*
   canonical :class:`~tools.universe_os_gap_analysis.models.AssessmentModel`.
   Every downstream artifact must be a lossless projection of this one model, so
   there is exactly one source of truth (Requirement 14.7).

2. **Fail-closed publish transaction.** :func:`publish_assessment` is the single
   publish gate that stands between a canonical model and its rendered
   artifacts. It runs the Task 10.1 validator *first* and refuses to emit *any*
   artifact when validation fails; it then renders every artifact into memory,
   enforces cross-artifact reference parity, and only commits the whole set to
   the output directory once *all* checks pass. If anything fails -- validation,
   a renderer raising, or a parity mismatch -- nothing is written and any prior
   valid assessment is left untouched (all-or-nothing; Requirement 9.7, 14.1).

This module reuses the Task 10.1 validator wholesale
(:func:`~tools.universe_os_gap_analysis.validator.validate_assessment_model`);
it never reimplements validation, mutates evidence, upgrades a status, or edits
any evaluator/product code. The concrete JSON/table/Markdown renderers are Task
11; here we only define the renderer *interface* (:class:`RenderedArtifact` and
the ``Renderer`` callable) and enforce the atomic, parity-checked publish
contract that those renderers must satisfy.

Fail-closed publish findings use the ``RPT-*`` error-code family (report/publish
concerns), mirroring the validator's conventions:

* ``RPT-PUBLISH-INVALID-MODEL`` -- the model failed validation, so no artifact
  may be published (the underlying validator findings are carried alongside).
* ``RPT-RENDER-FAILED`` -- a renderer raised while producing its artifact.
* ``RPT-DUPLICATE-ARTIFACT`` -- two renderers claimed the same artifact name.
* ``RPT-PARITY-FOREIGN-FACT`` -- an artifact references an identifier that does
  not exist in the canonical model (a renderer must never introduce facts that
  are not in the model; Requirement 14.7).
* ``RPT-PARITY-MISSING-PROJECTION`` -- an artifact that declared an exact
  required projection did not project it losslessly (Requirement 14.2, 14.3).
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable, Sequence

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle.
    from .manifest import ManifestBuilder

from .artifact_profile import validate_artifact_profile as _validate_artifact_profile
from .assessment_model_builder import (
    build_assessment_model,
    canonical_reference_ids,
)
from .models import (
    AssessmentModel,
    AssessmentRevision,
    CapabilityAssessment,
    CapabilityDomain,
    EvidenceConflict,
    EvidenceRecord,
    FindingSeverity,
    GapEntry,
    HardGate,
    ObservedConclusion,
    Recommendation,
    SourceInventoryEntry,
    TargetLevel,
    ValidationFinding,
    ValidationResult,
)
from .publish_transaction import _atomic_commit
from .validator import validate_assessment_model

# Preserve the historical wildcard imports of this module.
__all__ = [
    "RPT_DUPLICATE_ARTIFACT", "RPT_MANIFEST_FAILED", "RPT_PARITY_FOREIGN_FACT",
    "RPT_PARITY_MISSING_PROJECTION", "RPT_PUBLISH_INVALID_MODEL", "RPT_RENDER_FAILED",
    "TYPE_CHECKING", "AssessmentModel", "AssessmentRevision", "Callable",
    "CapabilityAssessment", "CapabilityDomain", "EvidenceConflict", "EvidenceRecord",
    "FindingSeverity", "GapEntry", "HardGate", "Iterable", "ObservedConclusion", "Path",
    "PublishResult", "Recommendation", "RenderedArtifact", "Renderer", "Sequence",
    "SourceInventoryEntry", "TargetLevel", "ValidationFinding", "ValidationResult",
    "annotations", "build_assessment_model", "canonical_reference_ids", "dataclass",
    "dataclasses", "os", "publish_assessment", "re", "shutil", "tempfile",
    "validate_assessment_model",
]

# --------------------------------------------------------------------------- #
# RPT-* : fail-closed publish-transaction error codes.                         #
# --------------------------------------------------------------------------- #
RPT_PUBLISH_INVALID_MODEL = "RPT-PUBLISH-INVALID-MODEL"
RPT_RENDER_FAILED = "RPT-RENDER-FAILED"
RPT_DUPLICATE_ARTIFACT = "RPT-DUPLICATE-ARTIFACT"
RPT_PARITY_FOREIGN_FACT = "RPT-PARITY-FOREIGN-FACT"
RPT_PARITY_MISSING_PROJECTION = "RPT-PARITY-MISSING-PROJECTION"
RPT_MANIFEST_FAILED = "RPT-MANIFEST-FAILED"
_RPT_ARTIFACT_TOO_LARGE = "RPT-ARTIFACT-TOO-LARGE"
_RPT_ARTIFACT_SET_TOO_LARGE = "RPT-ARTIFACT-SET-TOO-LARGE"


@dataclass(frozen=True, slots=True)
class RenderedArtifact:
    """A single artifact a renderer produced entirely in memory.

    ``content`` is the exact bytes to write. ``projected_ids`` is the set of
    canonical object identifiers the artifact references; the publish gate
    verifies these are all present in the canonical model (no foreign facts).
    When ``required_ids`` is not ``None`` the artifact declares that it is an
    *exact* lossless projection of that identifier set, and the gate verifies
    ``projected_ids == required_ids`` (Requirement 14.2, 14.3).
    """

    name: str
    content: bytes
    projected_ids: frozenset[str] = frozenset()
    required_ids: frozenset[str] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("artifact name must be a non-empty string")
        if not isinstance(self.content, (bytes, bytearray)):
            raise TypeError("artifact content must be bytes")
        object.__setattr__(self, "content", bytes(self.content))
        object.__setattr__(
            self, "projected_ids", frozenset(str(ref) for ref in self.projected_ids)
        )
        if self.required_ids is not None:
            object.__setattr__(
                self,
                "required_ids",
                frozenset(str(ref) for ref in self.required_ids),
            )


# A renderer turns the canonical model into exactly one in-memory artifact.
Renderer = Callable[[AssessmentModel], RenderedArtifact]


@dataclass(frozen=True, slots=True)
class PublishResult:
    """The outcome of a publish transaction.

    ``published`` is true only when validation, rendering, and parity all passed
    *and* the artifacts were committed (or buffered, in a dry run). ``validation``
    is the Task 10.1 result. ``findings`` carries every fail-closed publish
    finding (empty on success). ``artifacts`` are the in-memory rendered
    artifacts (always populated when rendering succeeded, even on parity
    failure, so callers can inspect them). ``written_paths`` lists the files
    actually committed to disk (empty on a dry run or any failure).
    """

    published: bool
    validation: ValidationResult
    findings: tuple[ValidationFinding, ...] = ()
    artifacts: tuple[RenderedArtifact, ...] = ()
    written_paths: tuple[str, ...] = ()


def publish_assessment(
    model: AssessmentModel,
    renderers: Sequence[Renderer] = (),
    *,
    output_dir: str | os.PathLike[str] | None = None,
    manifest_builder: "ManifestBuilder | None" = None,
    pre_commit_check: Callable[[], None] | None = None,
) -> PublishResult:
    """Validate, render, parity-check, and atomically publish a model.

    This is the all-or-nothing publish gate (Requirement 9.7, 14.1). The order is
    strict and fail-closed at every step:

    1. **Validate first.** Run the Task 10.1 validator. If the model is invalid,
       emit *nothing* and return ``published=False`` with the validator findings
       plus an ``RPT-PUBLISH-INVALID-MODEL`` finding. Only a valid model is ever
       allowed to reach a renderer.
    2. **Render into memory.** Invoke each renderer and buffer its artifact. A
       renderer that raises produces an ``RPT-RENDER-FAILED`` finding and aborts
       the publish; duplicate artifact names produce ``RPT-DUPLICATE-ARTIFACT``.
    3. **Parity-check.** Reject any artifact that references an identifier absent
       from the canonical model (``RPT-PARITY-FOREIGN-FACT``) or that fails to
       project its declared required identifier set losslessly
       (``RPT-PARITY-MISSING-PROJECTION``).
    3b. **Build the artifact manifest (optional).** When ``manifest_builder`` is
       given, it runs *inside* the staging window over the fully rendered,
       parity-checked artifact set, digesting their bytes and binding them to the
       revision fingerprint. The manifest joins the same atomic commit, so its
       digests always describe exactly the bytes written (Requirement 14.7). A
       manifest builder that raises, produces a non-artifact, collides with an
       existing name, or references a foreign identifier fails the whole publish
       (``RPT-MANIFEST-FAILED`` / ``RPT-DUPLICATE-ARTIFACT`` /
       ``RPT-PARITY-FOREIGN-FACT``) and nothing is written.
    3c. **Enforce the artifact profile.** The same per-file and whole-set byte
       bounds used by final validation are checked before any commit.
    4. **Commit atomically.** Only once every check passes are the buffered bytes
       written. ``output_dir`` is a dedicated artifact root: a new complete
       generation is staged, synced, and swapped as one directory while publishers
       for the same root are serialized. A failed swap restores the complete prior
       generation or leaves an explicit recoverable transaction. When
       ``output_dir`` is ``None`` the transaction is a dry run: artifacts are
       returned in memory and nothing is written.

    When ``pre_commit_check`` is provided, it runs once after rendering,
    parity-checking, and optional manifest construction are complete. For a
    durable publish it runs under the output-root publication lock after staging
    and syncing, but before the existing output is moved. For a dry run it runs
    immediately before the successful result is returned. The hook must be
    read-only. Any exception propagates unchanged and no output is changed.

    On any failure the function returns ``published=False`` and writes nothing;
    it never raises for a model/rendering/parity problem (every problem becomes a
    finding) so the caller sees the complete set of publish blockers at once.
    """

    if not isinstance(model, AssessmentModel):
        raise TypeError("model must be an AssessmentModel")

    # -- Step 1: validate first; a valid model is required to reach renderers. -
    validation = validate_assessment_model(model)
    if not validation.valid:
        finding = _finding(
            RPT_PUBLISH_INVALID_MODEL,
            ("9.7", "14.1"),
            (str(model.revision.repository_root_id),),
        )
        return PublishResult(
            published=False,
            validation=validation,
            findings=(finding, *validation.findings),
        )

    # -- Step 2: render every artifact into memory (buffer, do not write). ----
    artifacts: list[RenderedArtifact] = []
    seen_names: set[str] = set()
    render_findings: list[ValidationFinding] = []
    for renderer in renderers:
        try:
            artifact = renderer(model)
        except Exception:  # noqa: BLE001 - any renderer failure fails closed.
            render_findings.append(
                _finding(RPT_RENDER_FAILED, ("14.1",), (_renderer_name(renderer),))
            )
            # A renderer that raised leaves the transaction unpublishable.
            return PublishResult(
                published=False,
                validation=validation,
                findings=tuple(render_findings),
                artifacts=tuple(artifacts),
            )
        if not isinstance(artifact, RenderedArtifact):
            render_findings.append(
                _finding(RPT_RENDER_FAILED, ("14.1",), (_renderer_name(renderer),))
            )
            return PublishResult(
                published=False,
                validation=validation,
                findings=tuple(render_findings),
                artifacts=tuple(artifacts),
            )
        if artifact.name in seen_names:
            render_findings.append(
                _finding(RPT_DUPLICATE_ARTIFACT, ("14.1",), (artifact.name,))
            )
        seen_names.add(artifact.name)
        artifacts.append(artifact)

    # -- Step 3: parity-check every buffered artifact against the model. ------
    canonical = canonical_reference_ids(model)
    parity_findings = list(render_findings)
    for artifact in artifacts:
        foreign = sorted(artifact.projected_ids - canonical)
        if foreign:
            parity_findings.append(
                _finding(
                    RPT_PARITY_FOREIGN_FACT,
                    ("14.7",),
                    (artifact.name, *foreign),
                )
            )
        if artifact.required_ids is not None and (
            artifact.projected_ids != artifact.required_ids
        ):
            missing = sorted(artifact.required_ids - artifact.projected_ids)
            extra = sorted(artifact.projected_ids - artifact.required_ids)
            parity_findings.append(
                _finding(
                    RPT_PARITY_MISSING_PROJECTION,
                    ("14.2", "14.3"),
                    (artifact.name, *missing, *extra),
                )
            )

    if parity_findings:
        return PublishResult(
            published=False,
            validation=validation,
            findings=tuple(parity_findings),
            artifacts=tuple(artifacts),
        )

    # -- Step 3b: build the digest-bound artifact manifest, if requested. -----
    # The manifest digests the *other* artifacts, so it can only be built once
    # every artifact has been rendered and parity-checked -- but before commit,
    # so it joins the same all-or-nothing transaction.
    if manifest_builder is not None:
        try:
            manifest = manifest_builder(model, tuple(artifacts))
        except Exception:  # noqa: BLE001 - a manifest failure fails closed.
            return PublishResult(
                published=False,
                validation=validation,
                findings=(_finding(RPT_MANIFEST_FAILED, ("14.1", "14.7"),
                                   (str(model.revision.repository_root_id),)),),
                artifacts=tuple(artifacts),
            )
        manifest_findings: list[ValidationFinding] = []
        if not isinstance(manifest, RenderedArtifact):
            manifest_findings.append(
                _finding(RPT_MANIFEST_FAILED, ("14.1", "14.7"),
                         (str(model.revision.repository_root_id),))
            )
        else:
            if manifest.name in seen_names:
                manifest_findings.append(
                    _finding(RPT_DUPLICATE_ARTIFACT, ("14.1",), (manifest.name,))
                )
            foreign = sorted(manifest.projected_ids - canonical)
            if foreign:
                manifest_findings.append(
                    _finding(
                        RPT_PARITY_FOREIGN_FACT,
                        ("14.7",),
                        (manifest.name, *foreign),
                    )
                )
        if manifest_findings:
            return PublishResult(
                published=False,
                validation=validation,
                findings=tuple(manifest_findings),
                artifacts=tuple(artifacts),
            )
        seen_names.add(manifest.name)
        artifacts.append(manifest)

    profile_violation = _validate_artifact_profile(artifacts)
    if profile_violation is not None:
        return PublishResult(
            published=False,
            validation=validation,
            findings=(
                _finding(
                    _RPT_ARTIFACT_TOO_LARGE
                    if profile_violation.scope == "artifact"
                    else _RPT_ARTIFACT_SET_TOO_LARGE,
                    ("14.1",),
                    (profile_violation.artifact_name,),
                ),
            ),
            artifacts=tuple(artifacts),
        )

    # -- Step 4: commit atomically (or return in memory on a dry run). --------
    written: tuple[str, ...] = ()
    if output_dir is not None:
        written = _atomic_commit(
            output_dir, artifacts, pre_commit_check=pre_commit_check
        )
    elif pre_commit_check is not None:
        pre_commit_check()

    return PublishResult(
        published=True,
        validation=validation,
        findings=(),
        artifacts=tuple(artifacts),
        written_paths=written,
    )

def _finding(
    code: str,
    requirement_refs: Iterable[str],
    object_refs: Iterable[str],
) -> ValidationFinding:
    return ValidationFinding.from_references(
        severity=FindingSeverity.ERROR,
        code=code,
        requirement_refs=(str(ref) for ref in requirement_refs),
        object_refs=(_ref_token(ref) for ref in object_refs),
    )


# A hyphen must separate two nonempty segments of the stable identifier.
_REF_DISALLOWED = re.compile(r"[^A-Za-z0-9_.:-]|-(?=-|\Z)")


def _ref_token(value: object) -> str:
    """Coerce an arbitrary label into a valid stable-reference token.

    Object references on a :class:`ValidationFinding` must be valid stable
    identifiers. Canonical object IDs already are; artifact names or renderer
    names may contain characters (like ``/``) that are not, so those are mapped
    into the allowed alphabet rather than crashing the fail-closed publish path.
    """

    text = str(value)
    sanitized = _REF_DISALLOWED.sub("_", text)
    if not sanitized or not sanitized[0].isalpha():
        sanitized = f"artifact.{sanitized}" if sanitized else "artifact"
    return sanitized


def _renderer_name(renderer: Renderer) -> str:
    """Best-effort stable name for a renderer, for fail-closed findings."""

    name = getattr(renderer, "__name__", None)
    if isinstance(name, str) and name.strip():
        return name
    return "renderer"
