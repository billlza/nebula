"""Compatibility and strict-admission contracts for the userspace facade."""

from __future__ import annotations

import hashlib
import pickle
import unittest

from tests.universe_os_gap_analysis.evidence_fixtures import (
    make_evidence_bundle,
)
from tests.universe_os_gap_analysis.userspace_services_shell_fixtures import (
    FILESYSTEM_CAPABILITY_ID,
    ISOLATION_CAPABILITY_ID,
    make_evidence_record,
)
from tools.universe_os_gap_analysis.evaluators import (
    userspace_services_shell as facade,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_catalog import (
    USERSPACE_CHECKLIST as INTERNAL_CHECKLIST,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_evaluation import (
    UserspaceServicesShellEvaluator as InternalEvaluator,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_evaluation import (
    evaluate_userspace_services_shell as internal_evaluate,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    CapabilityKind as InternalCapabilityKind,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    ProcessBoundaryStrength as InternalBoundaryStrength,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    UserspaceChecklistItem as InternalChecklistItem,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    UserspaceDomainDraft as InternalDomainDraft,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    UserspaceEvaluation as InternalEvaluation,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    UserspaceGateGroup as InternalGateGroup,
)
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell_types import (
    gate_id as internal_gate_id,
)
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    EvidenceStatus,
    RevisionOrigin,
    TargetLevel,
    VerificationState,
)
from tools.universe_os_gap_analysis.serialization import stable_json_dumps

_PUBLIC_MODULE = (
    "tools.universe_os_gap_analysis.evaluators.userspace_services_shell"
)
_EXPECTED_PUBLIC_NAMES = (
    "CapabilityDomain",
    "CapabilityKind",
    "ClosedStrEnum",
    "Enum",
    "EvidenceBundle",
    "EvidenceKind",
    "EvidenceRecord",
    "EvidenceStatus",
    "GapCategory",
    "GapEntry",
    "GuardedEvidence",
    "Iterable",
    "Mapping",
    "MaturityScore",
    "Ownership",
    "ProcessBoundaryStrength",
    "ReferenceId",
    "Severity",
    "StableId",
    "TargetLevel",
    "USERSPACE_CHECKLIST",
    "UserspaceChecklistItem",
    "UserspaceDomainDraft",
    "UserspaceEvaluation",
    "UserspaceGateGroup",
    "UserspaceServicesShellEvaluator",
    "annotations",
    "dataclass",
    "evaluate_userspace_services_shell",
    "gate_id",
    "guard_evidence",
    "is_admitted_implementation",
    "reference",
    "stable_id",
)


class FacadeCompatibilityTests(unittest.TestCase):
    def test_original_public_namespace_is_preserved(self) -> None:
        self.assertEqual(
            tuple(name for name in dir(facade) if not name.startswith("_")),
            _EXPECTED_PUBLIC_NAMES,
        )

    def test_facade_reexports_canonical_objects(self) -> None:
        pairs = (
            (facade.ProcessBoundaryStrength, InternalBoundaryStrength),
            (facade.UserspaceGateGroup, InternalGateGroup),
            (facade.CapabilityKind, InternalCapabilityKind),
            (facade.UserspaceChecklistItem, InternalChecklistItem),
            (facade.UserspaceDomainDraft, InternalDomainDraft),
            (facade.UserspaceEvaluation, InternalEvaluation),
            (facade.UserspaceServicesShellEvaluator, InternalEvaluator),
            (facade.evaluate_userspace_services_shell, internal_evaluate),
            (facade.gate_id, internal_gate_id),
            (facade.USERSPACE_CHECKLIST, INTERNAL_CHECKLIST),
        )
        for public_object, internal_object in pairs:
            with self.subTest(public_object=public_object):
                self.assertIs(public_object, internal_object)

    def test_qualified_names_keep_the_original_pickle_surface(self) -> None:
        symbols = (
            facade.ProcessBoundaryStrength,
            facade.UserspaceGateGroup,
            facade.CapabilityKind,
            facade.UserspaceChecklistItem,
            facade.UserspaceDomainDraft,
            facade.UserspaceEvaluation,
            facade.UserspaceServicesShellEvaluator,
            facade.evaluate_userspace_services_shell,
            facade.gate_id,
        )
        for symbol in symbols:
            self.assertEqual(symbol.__module__, _PUBLIC_MODULE)

        serialized = pickle.dumps(symbols, protocol=5)
        self.assertNotIn(b"userspace_services_shell_types", serialized)
        self.assertNotIn(b"userspace_services_shell_evaluation", serialized)
        self.assertEqual(pickle.loads(serialized), symbols)

    def test_evaluation_pickle_preserves_stable_json_and_hash(self) -> None:
        result = facade.evaluate_userspace_services_shell(
            facade.EvidenceBundle(records=(), by_claim_key={})
        )
        before = stable_json_dumps(result)
        restored = pickle.loads(pickle.dumps(result, protocol=5))
        after = stable_json_dumps(restored)
        self.assertEqual(restored, result)
        self.assertEqual(after, before)
        self.assertEqual(
            hashlib.sha256(after.encode()).digest(),
            hashlib.sha256(before.encode()).digest(),
        )


class StrictEvidenceAdmissionTests(unittest.TestCase):
    def _boundary_record(
        self,
        *,
        evidence_kind: EvidenceKind = EvidenceKind.SOURCE,
        origin: RevisionOrigin = RevisionOrigin.CURRENT_WORKTREE,
        capability_id: str = ISOLATION_CAPABILITY_ID,
        target_level: TargetLevel = TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        verification_state: VerificationState = VerificationState.VALIDATED,
    ) -> facade.EvidenceRecord:
        return make_evidence_record(
            claim_key="source:kernel/process.nb",
            claim=(
                "A Nebula-owned process supervisor enforces address-space isolation."
            ),
            status=EvidenceStatus.REPO_PREVIEW,
            evidence_kind=evidence_kind,
            origin=origin,
            source_path="kernel/process.nb",
            capability_id=capability_id,
            target_level=target_level,
            verification_state=verification_state,
        )

    def test_boundary_requires_direct_validated_exact_scope_and_claim_guard(self) -> None:
        rejected = (
            self._boundary_record(
                verification_state=VerificationState.NOT_RUN,
            ),
            self._boundary_record(
                capability_id=FILESYSTEM_CAPABILITY_ID,
            ),
            self._boundary_record(
                target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
            ),
            self._boundary_record(
                evidence_kind=EvidenceKind.SPECIFICATION,
            ),
            self._boundary_record(
                origin=RevisionOrigin.TAGGED_RELEASE,
            ),
        )
        for record in rejected:
            with self.subTest(record=record):
                result = facade.evaluate_userspace_services_shell(
                    make_evidence_bundle(record)
                )
                self.assertIs(
                    result.process_boundary_strength,
                    facade.ProcessBoundaryStrength.ABSENT,
                )

        admitted = facade.evaluate_userspace_services_shell(
            make_evidence_bundle(self._boundary_record())
        )
        self.assertIs(
            admitted.process_boundary_strength,
            facade.ProcessBoundaryStrength.NEBULA_OWNED,
        )

    def test_userspace_capability_requires_boundary_and_its_own_exact_scope(self) -> None:
        boundary = self._boundary_record()
        filesystem = make_evidence_record(
            claim_key="source:services/filesystem.nb",
            claim="A filesystem and storage stack is implemented.",
            status=EvidenceStatus.REPO_PREVIEW,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            source_path="services/filesystem.nb",
            capability_id=FILESYSTEM_CAPABILITY_ID,
            target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        )
        admitted = facade.evaluate_userspace_services_shell(
            make_evidence_bundle(boundary, filesystem)
        ).draft_for(FILESYSTEM_CAPABILITY_ID)
        assert admitted is not None
        self.assertTrue(admitted.satisfied)

        wrong_scope = make_evidence_record(
            claim_key="source:services/filesystem.nb",
            claim="A filesystem and storage stack is implemented.",
            status=EvidenceStatus.REPO_PREVIEW,
            origin=RevisionOrigin.CURRENT_WORKTREE,
            source_path="services/filesystem.nb",
            capability_id=ISOLATION_CAPABILITY_ID,
            target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        )
        rejected = facade.evaluate_userspace_services_shell(
            make_evidence_bundle(boundary, wrong_scope)
        ).draft_for(FILESYSTEM_CAPABILITY_ID)
        assert rejected is not None
        self.assertFalse(rejected.satisfied)


if __name__ == "__main__":
    unittest.main()
