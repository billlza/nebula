"""Translate repository observations into evidence candidates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .adapters import (
    AdapterBundle,
    CaseManifest,
    MetadataRecord,
    WorkflowJobDefinition,
)
from .current_evidence import CurrentEvidenceResolver
from .evidence_core import ClaimInput
from .evidence_source_roles import evidence_source_role
from .execution import ExecutionEvidence, ExecutionRevisionSnapshot
from .gate_registry import GateDefinition, SourceDocumentMapping
from .models import (
    AssessmentRevision,
    EvidenceKind,
    EvidenceScope,
    EvidenceStatus,
    ExecutionState,
    LocationKind,
    RevisionOrigin,
    SourceInventoryEntry,
    SourceLocation,
    VerificationState,
)


_GATE_STATUS_TO_EVIDENCE_STATUS: dict[str, EvidenceStatus] = {
    "experimental": EvidenceStatus.EXPERIMENTAL,
    "candidate": EvidenceStatus.EXPERIMENTAL,
    "accepted": EvidenceStatus.EXPERIMENTAL,
}

_ANCHOR_KIND_PRIORITY: tuple[tuple[str, LocationKind], ...] = (
    ("Heading:", LocationKind.HEADING),
    ("Symbol:", LocationKind.SYMBOL),
    ("ManifestKey:", LocationKind.MANIFEST_KEY),
    ("CaseId:", LocationKind.CASE_ID),
    ("WorkflowJob:", LocationKind.WORKFLOW_JOB),
)

_EXECUTION_STATE_TO_VERIFICATION: dict[ExecutionState, VerificationState] = {
    ExecutionState.VALIDATED: VerificationState.VALIDATED,
    ExecutionState.NOT_RUN: VerificationState.NOT_RUN,
    ExecutionState.UNAVAILABLE: VerificationState.UNAVAILABLE,
    ExecutionState.FAILED: VerificationState.FAILED,
}


@dataclass(frozen=True, slots=True)
class _EvidenceInputBuilder:
    revision: AssessmentRevision
    origin_by_path: Mapping[str, RevisionOrigin]
    default_origin: RevisionOrigin
    resolver: CurrentEvidenceResolver

    def build(
        self,
        entries: tuple[SourceInventoryEntry, ...],
        bundle: AdapterBundle,
        executions: tuple[ExecutionEvidence, ...],
    ) -> list[ClaimInput]:
        inputs: list[ClaimInput] = []
        inputs.extend(self._inventory_inputs(entries))
        inputs.extend(self._gate_inputs(bundle.gates))
        inputs.extend(self._mapping_inputs(bundle.source_mappings, bundle.gates))
        inputs.extend(self._case_inputs(bundle.cases))
        inputs.extend(self._gate_case_inputs(bundle.gates, bundle.cases))
        inputs.extend(self._workflow_inputs(bundle.workflow_jobs))
        inputs.extend(
            self._metadata_inputs(
                bundle.release_metadata, EvidenceKind.RELEASE, "release"
            )
        )
        inputs.extend(
            self._metadata_inputs(
                bundle.artifact_metadata, EvidenceKind.ARTIFACT, "artifact"
            )
        )
        inputs.extend(self._execution_inputs(executions))
        return inputs

    def _origin(self, path: str) -> RevisionOrigin:
        return self.origin_by_path.get(path, self.default_origin)

    def _inventory_inputs(
        self, entries: tuple[SourceInventoryEntry, ...]
    ) -> list[ClaimInput]:
        results: list[ClaimInput] = []
        for entry in entries:
            if not entry.inspected:
                continue
            kind, plan_only, scope, prefix, description = evidence_source_role(
                entry.category
            )
            if kind is None:
                continue
            path = str(entry.path)
            admission = self.resolver.for_source(
                path,
                category=entry.category,
                origin=entry.revision_origin,
                inspected=entry.inspected,
                execution_state=entry.execution_state,
            )
            results.append(
                ClaimInput(
                    claim_key=f"{prefix}:{path}",
                    claim=f"{description} at {path}.",
                    evidence_kind=kind,
                    origin=entry.revision_origin,
                    source_path=path,
                    location=_anchor_location(entry.stable_anchors, path),
                    scope=admission.scope if admission is not None else scope,
                    proposed_status=(
                        admission.status if admission is not None else None
                    ),
                    limitations=(admission.relationship,) if admission else (),
                    plan_only=plan_only,
                    verification_state=_EXECUTION_STATE_TO_VERIFICATION[
                        entry.execution_state
                    ],
                )
            )
        return results

    def _gate_inputs(
        self, gates: tuple[GateDefinition, ...]
    ) -> list[ClaimInput]:
        results: list[ClaimInput] = []
        for gate in gates:
            planned = gate.status == "planned"
            results.append(
                ClaimInput(
                    claim_key=f"gate:{gate.gate_id}",
                    claim=f"Gate {gate.gate_id}: {gate.title}",
                    evidence_kind=EvidenceKind.SPECIFICATION,
                    origin=self._origin(gate.source_path),
                    source_path=gate.source_path,
                    location=SourceLocation(
                        kind=LocationKind.MANIFEST_KEY, value=gate.gate_id
                    ),
                    proposed_status=(
                        None
                        if planned
                        else _GATE_STATUS_TO_EVIDENCE_STATUS[gate.status]
                    ),
                    plan_only=planned,
                )
            )
            results.append(
                ClaimInput(
                    claim_key=f"non-claim:gate:{gate.gate_id}",
                    claim=gate.non_claim,
                    evidence_kind=EvidenceKind.NON_CLAIM,
                    origin=self._origin(gate.source_path),
                    source_path=gate.source_path,
                    location=SourceLocation(
                        kind=LocationKind.MANIFEST_KEY,
                        value=f"{gate.gate_id}.non_claim",
                    ),
                    negative_claim=True,
                )
            )
        return results

    def _mapping_inputs(
        self,
        mappings: tuple[SourceDocumentMapping, ...],
        gates: tuple[GateDefinition, ...],
    ) -> list[ClaimInput]:
        gate_by_id = {gate.gate_id: gate for gate in gates}
        results: list[ClaimInput] = []
        for mapping in mappings:
            for gate_id in mapping.gate_ids:
                gate = gate_by_id[gate_id]
                planned = gate.status == "planned"
                results.append(
                    ClaimInput(
                        claim_key=f"gate:{gate_id}",
                        claim=f"{mapping.relationship} ({mapping.path} -> {gate_id})",
                        evidence_kind=EvidenceKind.SPECIFICATION,
                        origin=self._origin(mapping.path),
                        source_path=mapping.path,
                        location=SourceLocation(
                            kind=LocationKind.MANIFEST_KEY, value=gate_id
                        ),
                        proposed_status=(
                            None
                            if planned
                            else _GATE_STATUS_TO_EVIDENCE_STATUS[gate.status]
                        ),
                        plan_only=planned,
                    )
                )
        return results

    def _case_inputs(
        self, cases: tuple[CaseManifest, ...]
    ) -> list[ClaimInput]:
        return [
            ClaimInput(
                claim_key=f"test:{case.case_id}",
                claim=f"Test case {case.case_id} is defined in suite {case.suite}.",
                evidence_kind=EvidenceKind.TEST_DEFINITION,
                origin=self._origin(case.path),
                source_path=case.path,
                location=SourceLocation(
                    kind=LocationKind.CASE_ID, value=case.case_id
                ),
                verification_state=_EXECUTION_STATE_TO_VERIFICATION[
                    case.execution_state
                ],
            )
            for case in cases
        ]

    def _gate_case_inputs(
        self,
        gates: tuple[GateDefinition, ...],
        cases: tuple[CaseManifest, ...],
    ) -> list[ClaimInput]:
        case_by_id = {case.case_id: case for case in cases}
        results: list[ClaimInput] = []
        for gate in gates:
            planned = gate.status == "planned"
            for case_id in gate.evidence_case_ids:
                case = case_by_id[case_id]
                results.append(
                    ClaimInput(
                        claim_key=f"gate:{gate.gate_id}",
                        claim=(
                            f"Test case {case.case_id} is declared as definition-only "
                            f"evidence for gate {gate.gate_id}."
                        ),
                        evidence_kind=EvidenceKind.TEST_DEFINITION,
                        origin=self._origin(case.path),
                        source_path=case.path,
                        location=SourceLocation(
                            kind=LocationKind.CASE_ID, value=case.case_id
                        ),
                        proposed_status=(
                            None
                            if planned
                            else _GATE_STATUS_TO_EVIDENCE_STATUS[gate.status]
                        ),
                        plan_only=planned,
                        verification_state=_EXECUTION_STATE_TO_VERIFICATION[
                            case.execution_state
                        ],
                    )
                )
        return results

    def _workflow_inputs(
        self, jobs: tuple[WorkflowJobDefinition, ...]
    ) -> list[ClaimInput]:
        return [
            ClaimInput(
                claim_key=f"workflow:{job.workflow_path}#{job.job_id}",
                claim=f"Workflow job {job.job_id} is defined in {job.workflow_path}.",
                evidence_kind=EvidenceKind.WORKFLOW,
                origin=self._origin(job.workflow_path),
                source_path=job.workflow_path,
                location=SourceLocation(
                    kind=LocationKind.WORKFLOW_JOB, value=job.job_id
                ),
                verification_state=_EXECUTION_STATE_TO_VERIFICATION[
                    job.execution_state
                ],
            )
            for job in jobs
        ]

    def _metadata_inputs(
        self,
        records: tuple[MetadataRecord, ...],
        kind: EvidenceKind,
        prefix: str,
    ) -> list[ClaimInput]:
        return [
            ClaimInput(
                claim_key=f"{prefix}:{record.metadata_kind}:{record.identity}",
                claim=(
                    f"{record.metadata_kind} metadata {record.identity} "
                    f"from {record.source_path}."
                ),
                evidence_kind=kind,
                origin=self._origin(record.source_path),
                source_path=record.source_path,
                location=SourceLocation(
                    kind=LocationKind.MANIFEST_KEY,
                    value=f"{record.metadata_kind}:{record.identity}",
                ),
                verification_state=_EXECUTION_STATE_TO_VERIFICATION[
                    record.execution_state
                ],
            )
            for record in records
        ]

    def _execution_inputs(
        self, executions: tuple[ExecutionEvidence, ...]
    ) -> list[ClaimInput]:
        results: list[ClaimInput] = []
        expected_revision = ExecutionRevisionSnapshot.from_revision(self.revision)
        for evidence in executions:
            artifact = evidence.stdout_artifact or evidence.stderr_artifact
            if artifact is None:
                continue
            admission = self.resolver.for_test_execution(
                evidence.command_id,
                gate_pass=evidence.gate_pass,
                revision_matches=(
                    evidence.before_revision == expected_revision
                    and evidence.after_revision == expected_revision
                ),
            )
            results.append(
                ClaimInput(
                    claim_key=f"execution:{evidence.command_id}",
                    claim=(
                        f"Local command {evidence.command_id} produced execution "
                        f"outcome {evidence.outcome.value}."
                    ),
                    evidence_kind=EvidenceKind.TEST_EXECUTION,
                    origin=RevisionOrigin.EXECUTION_ARTIFACT,
                    source_path=artifact.path,
                    location=SourceLocation(
                        kind=LocationKind.MANIFEST_KEY, value=str(evidence.id)
                    ),
                    scope=(
                        admission.scope if admission is not None else EvidenceScope()
                    ),
                    proposed_status=(
                        admission.status if admission is not None else None
                    ),
                    limitations=(admission.relationship,) if admission else (),
                    verification_state=_EXECUTION_STATE_TO_VERIFICATION[
                        evidence.execution_state
                    ],
                )
            )
        return results


def _anchor_location(
    anchors: tuple[str, ...], source_path: str
) -> SourceLocation:
    for prefix, kind in _ANCHOR_KIND_PRIORITY:
        candidates = sorted(anchor for anchor in anchors if anchor.startswith(prefix))
        if candidates:
            return SourceLocation(kind=kind, value=candidates[0][len(prefix):])
    return SourceLocation(kind=LocationKind.HEADING, value=f"File:{source_path}")


def build_claim_inputs(
    revision: AssessmentRevision,
    entries: tuple[SourceInventoryEntry, ...],
    bundle: AdapterBundle,
    executions: tuple[ExecutionEvidence, ...],
) -> list[ClaimInput]:
    """Build candidates without applying normalization or conflict policy."""

    origin_by_path = {str(entry.path): entry.revision_origin for entry in entries}
    default_origin = (
        RevisionOrigin.COMMITTED_REVISION
        if revision.worktree_clean
        else RevisionOrigin.CURRENT_WORKTREE
    )
    builder = _EvidenceInputBuilder(
        revision=revision,
        origin_by_path=origin_by_path,
        default_origin=default_origin,
        resolver=CurrentEvidenceResolver(bundle.current_evidence_bindings),
    )
    return builder.build(entries, bundle, executions)


__all__ = ["build_claim_inputs"]
