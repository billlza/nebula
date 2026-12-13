"""Shared declarative capability-evaluator framework (Task 5.x foundation).

The Domain Evaluators described in the design consume the Task 4.1
:class:`~tools.universe_os_gap_analysis.evidence.EvidenceBundle` and the Task 4.3
:class:`~tools.universe_os_gap_analysis.claim_guard.GuardedEvidence` layer and
emit a :class:`DomainDraft`: one :class:`~tools.universe_os_gap_analysis.models.CapabilityDomain`
plus the :class:`~tools.universe_os_gap_analysis.models.GapEntry` values that the
Maturity Assessor (Task 8) and gap register (Task 9) later consume.

This module introduces the *reusable* declarative machinery so that the
language/type-system evaluator (Task 5.1), the memory/concurrency/safety
evaluator (Task 5.2), and the ABI/backend/runtime/kernel/userspace evaluators
(Tasks 6.x, 7.x) all describe their domains as data (a :class:`DeclarativeChecklist`)
and share one deterministic evaluation engine (:class:`ChecklistEvaluator`).

Design intent (from design.md "Domain Evaluators"):

* Every checklist item carries a *capability key*, a *target level*, the
  *allowed evidence kinds*, its *specification*, *parser/typechecker
  implementation entries*, *compatibility-policy* sources, *test/gate*
  references, known *non-claims*, a *gap-classification rule*, and an
  *acceptance-evidence* template.
* The three semantic layers -- specification, parser/typechecker
  implementation, and compatibility policy -- are kept **separate** so the
  engine can distinguish "documented", "implemented", and "stabilized" and
  produce the correct gap kind.
* The engine never mutates evidence, never upgrades a status, and is
  order-independent: matching an item against evidence is a pure function of the
  evidence source paths, kinds, and claim keys.

Scope boundaries (owned by later tasks): the engine assigns raw scores or caps
nothing (Maturity Assessor, Task 8), does not rank gaps (Task 9), and does not
render anything (Task 11). It only classifies evidence into layers per item and
emits the gap entries mandated by each item's classification rule.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping

from .claim_guard import GuardedEvidence
from .current_evidence import (
    is_admitted_implementation,
    record_may_describe_capability,
)
from .evaluator_matching import MatchedLayers as _MatchedLayers
from .evaluator_schema import (
    ChecklistItem,
    DeclarativeChecklist,
    EvidenceLayer,
)
from .evaluator_schema import path_matches as _path_matches
from .evidence import EvidenceBundle
from .evidence_policy import STATUS_STRENGTH_RANK
from .identifiers import ReferenceId, RepositoryPath, StableId, reference, stable_id
from .models import (
    CapabilityDomain,
    ClosedStrEnum,
    EvidenceKind,
    EvidenceRecord,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    Severity,
    TargetLevel,
)

# Preserve the historical wildcard imports of this module.
__all__ = [
    "STATUS_STRENGTH_RANK", "CapabilityDomain", "ChecklistEvaluator", "ChecklistItem",
    "ChecklistItemFinding", "ClosedStrEnum", "DeclarativeChecklist", "DomainDraft",
    "EvidenceBundle", "EvidenceKind", "EvidenceLayer", "EvidenceRecord",
    "EvidenceStatus", "GapCategory", "GapEntry", "GuardedEvidence", "Iterable",
    "Mapping", "ReferenceId", "RepositoryPath", "Severity", "StableId", "TargetLevel",
    "annotations", "dataclass", "field", "is_admitted_implementation",
    "record_may_describe_capability", "reference", "stable_id",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class ChecklistItemFinding:
    """Per-item classification: which layers matched and which gaps were emitted."""

    item_key: str
    item_id: ReferenceId
    aspect: str
    has_specification: bool
    has_parser_typechecker: bool
    has_compatibility_policy: bool
    has_test_gate: bool
    current_status: EvidenceStatus
    evidence_by_layer: Mapping[EvidenceLayer, tuple[ReferenceId, ...]]
    contextual_evidence_ids: tuple[ReferenceId, ...]
    gap_ids: tuple[ReferenceId, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "item_id", reference(self.item_id))
        if not isinstance(self.current_status, EvidenceStatus):
            raise TypeError("current_status must be an EvidenceStatus")
        object.__setattr__(
            self,
            "evidence_by_layer",
            {layer: tuple(ids) for layer, ids in self.evidence_by_layer.items()},
        )
        object.__setattr__(
            self,
            "contextual_evidence_ids",
            tuple(sorted({reference(ref) for ref in self.contextual_evidence_ids}, key=str)),
        )
        object.__setattr__(self, "gap_ids", tuple(self.gap_ids))

    @property
    def matched_evidence_ids(self) -> tuple[ReferenceId, ...]:
        seen: dict[str, ReferenceId] = {}
        for ids in self.evidence_by_layer.values():
            for ref in ids:
                seen[str(ref)] = reference(ref)
        for ref in self.contextual_evidence_ids:
            seen[str(ref)] = reference(ref)
        return tuple(seen[key] for key in sorted(seen))


@dataclass(frozen=True, slots=True)
class DomainDraft:
    """An evaluator's output: one capability domain plus its gaps and findings."""

    domain: CapabilityDomain
    gaps: tuple[GapEntry, ...]
    findings: tuple[ChecklistItemFinding, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        gaps = tuple(self.gaps)
        if not all(isinstance(gap, GapEntry) for gap in gaps):
            raise TypeError("gaps must contain GapEntry values")
        findings = tuple(self.findings)
        if not all(isinstance(item, ChecklistItemFinding) for item in findings):
            raise TypeError("findings must contain ChecklistItemFinding values")
        object.__setattr__(self, "gaps", tuple(sorted(gaps, key=lambda gap: str(gap.id))))
        object.__setattr__(
            self, "findings", tuple(sorted(findings, key=lambda item: item.item_key))
        )

    def gaps_by_category(self, category: GapCategory) -> tuple[GapEntry, ...]:
        return tuple(gap for gap in self.gaps if gap.primary_category is category)

    def finding_for(self, item_key: str) -> ChecklistItemFinding | None:
        for finding in self.findings:
            if finding.item_key == item_key:
                return finding
        return None


class ChecklistEvaluator:
    """Deterministically evaluate a declarative checklist against evidence.

    The engine matches each :class:`ChecklistItem` against the evidence bundle by
    source path (specification, implementation, compatibility policy) and by
    claim key (test/gate references), summarizes the item's current status from
    the Claim Guard, and emits gap entries per the shared classification rule:

    * every documented feature yields a ``Language_Gap`` referencing its
      authoritative source and any direct implementation evidence
      (Requirement 5.3); and
    * a feature with parser/typechecker implementation but no compatibility
      policy yields an additional semantic-stability ``Verification_Gap``
      (Requirement 5.4).

    Subclasses may override :meth:`classify_item_gaps` to add domain-specific
    gap rules; the base rule already satisfies the language/type-system needs.
    """

    def evaluate(
        self,
        checklist: DeclarativeChecklist,
        bundle: EvidenceBundle,
        guarded: GuardedEvidence | None = None,
    ) -> DomainDraft:
        if not isinstance(checklist, DeclarativeChecklist):
            raise TypeError("checklist must be a DeclarativeChecklist")
        if not isinstance(bundle, EvidenceBundle):
            raise TypeError("bundle must be an EvidenceBundle")
        if guarded is not None and not isinstance(guarded, GuardedEvidence):
            raise TypeError("guarded must be a GuardedEvidence or None")

        records = self._candidate_records(checklist, bundle.records)
        statuses = {str(record.id): record.status for record in records}
        if guarded is not None:
            for claim in guarded.claims:
                if claim.evidence_id in statuses:
                    statuses[str(claim.evidence_id)] = claim.status
        findings: list[ChecklistItemFinding] = []
        gaps: list[GapEntry] = []
        domain_evidence: set[ReferenceId] = set()
        domain_id = reference(checklist.domain_id)

        for item in checklist.items:
            matched = self._match_item(item, records, str(domain_id), checklist.target_level)
            status = max(
                (statuses[ref] for ref in matched.admitted_ids),
                key=STATUS_STRENGTH_RANK.__getitem__,
                default=EvidenceStatus.UNKNOWN,
            )
            item_gaps = self.classify_item_gaps(
                checklist=checklist,
                item=item,
                matched=matched,
                current_status=status,
                domain_id=domain_id,
            )
            gaps.extend(item_gaps)
            gap_ids = tuple(reference(gap.id) for gap in item_gaps)
            domain_evidence.update(matched.all_ids)
            findings.append(
                ChecklistItemFinding(
                    item_key=item.key,
                    item_id=reference(item.item_id),
                    aspect=item.aspect,
                    has_specification=bool(matched.by_layer.get(EvidenceLayer.SPECIFICATION)),
                    has_parser_typechecker=bool(
                        matched.by_layer.get(EvidenceLayer.PARSER_TYPECHECKER)
                    ),
                    has_compatibility_policy=bool(
                        matched.by_layer.get(EvidenceLayer.COMPATIBILITY_POLICY)
                    ),
                    has_test_gate=bool(matched.by_layer.get(EvidenceLayer.TEST_GATE)),
                    current_status=status,
                    evidence_by_layer=matched.frozen(),
                    contextual_evidence_ids=tuple(matched.contextual_ids),
                    gap_ids=gap_ids,
                )
            )

        domain = CapabilityDomain(
            id=checklist.domain_id,
            name=checklist.name,
            target_level=checklist.target_level,
            description=checklist.description,
            mandatory_for_target=checklist.mandatory_for_target,
            checklist_ids=tuple(reference(item.item_id) for item in checklist.items),
            evidence_ids=tuple(sorted(domain_evidence, key=str)),
            gap_ids=tuple(reference(gap.id) for gap in gaps),
        )
        return DomainDraft(domain=domain, gaps=tuple(gaps), findings=tuple(findings))

    # -- classification --------------------------------------------------- #

    def classify_item_gaps(
        self,
        *,
        checklist: DeclarativeChecklist,
        item: ChecklistItem,
        matched: _MatchedLayers,
        current_status: EvidenceStatus,
        domain_id: ReferenceId,
    ) -> tuple[GapEntry, ...]:
        """Emit the gap entries for one checklist item (shared base rule).

        The base rule implements Requirements 5.3 and 5.4. Documented features
        always produce a ``Language_Gap``; features that have implementation but
        no compatibility policy additionally produce a semantic-stability
        ``Verification_Gap``. Both gaps keep exactly one primary category.
        """

        gaps: list[GapEntry] = []
        impl_ids = matched.layer_ids(EvidenceLayer.PARSER_TYPECHECKER)
        spec_ids = matched.layer_ids(EvidenceLayer.SPECIFICATION)

        # Requirement 5.3: a documented language feature yields a Language_Gap
        # that references the authoritative source path and any direct
        # implementation evidence.
        observed = self._language_observed_fact(item, spec_ids, impl_ids, current_status)
        gaps.append(
            GapEntry(
                id=stable_id("gap", "language", item.key),
                title=f"Normative language contract: {item.title}",
                primary_category=GapCategory.LANGUAGE,
                secondary_categories=(),
                domain_ids=(domain_id,),
                current_status=current_status,
                target_level=checklist.target_level,
                severity=self._severity(item),
                dependencies=(),
                acceptance_evidence=item.acceptance_evidence,
                recommended_owner_area=item.recommended_owner_area,
                dependency_criticality=item.dependency_criticality,
                safety_impact=item.safety_impact,
                claim_risk=item.claim_risk,
                target_unblock_value=item.target_unblock_value,
                observed_fact=observed,
                recommendation=(
                    f"Publish and freeze the normative semantics for {item.title} "
                    "with a versioned compatibility contract before depending on it "
                    "for system-level work."
                ),
            )
        )

        # Requirement 5.4: parser/typechecker support without a compatibility
        # policy is a semantic-stability Verification_Gap.
        if impl_ids and not matched.layer_ids(EvidenceLayer.COMPATIBILITY_POLICY):
            gaps.append(
                GapEntry(
                    id=stable_id("gap", "verification", item.key),
                    title=f"Semantic stability: {item.title}",
                    primary_category=GapCategory.VERIFICATION,
                    secondary_categories=(),
                    domain_ids=(domain_id,),
                    current_status=current_status,
                    target_level=checklist.target_level,
                    severity=self._severity(item),
                    dependencies=(),
                    acceptance_evidence=(
                        (f"A published compatibility/stability policy governing {item.title} "
                         "with cross-revision guarantees and a negative-change process."),
                    ),
                    recommended_owner_area=item.recommended_owner_area,
                    dependency_criticality=item.dependency_criticality,
                    safety_impact=item.safety_impact,
                    claim_risk=item.claim_risk + 1,
                    target_unblock_value=item.target_unblock_value,
                    observed_fact=(
                        f"{item.title} has parser/typechecker implementation evidence "
                        f"({', '.join(str(ref) for ref in impl_ids)}) but no compatibility "
                        "policy, so its semantics are not yet stable across revisions."
                    ),
                    recommendation=(
                        f"Define a compatibility policy for {item.title} so implemented "
                        "behavior cannot silently change between revisions."
                    ),
                )
            )
        return tuple(gaps)

    # -- helpers ---------------------------------------------------------- #

    @staticmethod
    def _candidate_records(
        checklist: DeclarativeChecklist, records: tuple[EvidenceRecord, ...]
    ) -> tuple[EvidenceRecord, ...]:
        """Filter once by the union of selectors. Admission remains per item."""

        paths: set[str] = set()
        gates: set[str] = set()
        for item in checklist.items:
            paths.update(
                item.specification_paths, item.implementation_entries, item.compatibility_policy_paths
            )
            gates.update(item.test_gate_refs)
        directories = tuple(entry for entry in paths if entry.endswith("/"))
        return tuple(
            record
            for record in records
            if record.source_path in paths
            or any(_path_matches(record.source_path, entry) for entry in directories)
            or any(gate in record.claim_key for gate in gates)
        )

    @staticmethod
    def _match_item(
        item: ChecklistItem,
        records: tuple[EvidenceRecord, ...],
        capability_id: str,
        target_level: TargetLevel,
    ) -> _MatchedLayers:
        matched = _MatchedLayers()
        for record in records:
            source_path = str(record.source_path)
            specification_match = any(
                _path_matches(source_path, entry)
                for entry in item.specification_paths
            )
            implementation_match = any(
                _path_matches(source_path, entry)
                for entry in item.implementation_entries
            )
            compatibility_match = any(
                _path_matches(source_path, entry)
                for entry in item.compatibility_policy_paths
            )
            gate_match = any(
                gate_ref in record.claim_key for gate_ref in item.test_gate_refs
            )
            if not (specification_match or implementation_match or compatibility_match or gate_match):
                continue
            ref = reference(record.id)
            if not record_may_describe_capability(
                record, capability_id, target_level
            ):
                matched.add_contextual(ref)
                continue
            if specification_match:
                matched.add(EvidenceLayer.SPECIFICATION, ref)
            if implementation_match:
                if is_admitted_implementation(record, capability_id, target_level):
                    matched.add(EvidenceLayer.PARSER_TYPECHECKER, ref)
                else:
                    matched.add_contextual(ref)
            if compatibility_match:
                matched.add(EvidenceLayer.COMPATIBILITY_POLICY, ref)
            if gate_match:
                matched.add(EvidenceLayer.TEST_GATE, ref)
        return matched

    @staticmethod
    def _language_observed_fact(
        item: ChecklistItem,
        spec_ids: tuple[ReferenceId, ...],
        impl_ids: tuple[ReferenceId, ...],
        current_status: EvidenceStatus,
    ) -> str:
        spec_paths = ", ".join(str(path) for path in item.specification_paths) or "(none)"
        impl_note = (
            f"direct implementation evidence {', '.join(str(ref) for ref in impl_ids)}"
            if impl_ids
            else "no direct implementation evidence"
        )
        return (
            f"{item.title} is documented in {spec_paths} with {impl_note}; "
            f"current classified status is {current_status.value}."
        )

    @staticmethod
    def _severity(item: ChecklistItem) -> Severity:
        if item.safety_impact >= 2:
            return Severity.CRITICAL
        if item.safety_impact == 1 or item.dependency_criticality >= 2:
            return Severity.HIGH
        if item.dependency_criticality == 1:
            return Severity.MEDIUM
        return Severity.LOW
