"""Compatibility and strict-admission contracts for the ABI/backend evaluator."""

from __future__ import annotations

import pickle
import unittest

from tests.universe_os_gap_analysis import test_abi_backend_evaluator as fixtures
from tools.universe_os_gap_analysis.evaluators import (
    abi_backend,
    abi_backend_catalog,
    abi_backend_results,
    abi_backend_types,
)
from tools.universe_os_gap_analysis.models import (
    EvidenceStatus,
    RevisionOrigin,
    TargetLevel,
    VerificationState,
)


class ExactAdmissionTests(unittest.TestCase):
    def test_freestanding_abi_rejects_unvalidated_or_wrong_scope_evidence(self) -> None:
        cases = (
            fixtures._record(
                claim_key="source:runtime/runtime_abi.hpp#not-run",
                claim="The freestanding runtime ABI defines the runtime ABI calling layout.",
                status=EvidenceStatus.REPO_PREVIEW,
                origin=RevisionOrigin.CURRENT_WORKTREE,
                source_path="runtime/runtime_abi.hpp",
                verification_state=VerificationState.NOT_RUN,
                capability_id=fixtures._RUNTIME,
                target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
            ),
            fixtures._record(
                claim_key="source:runtime/runtime_abi.hpp#wrong-capability",
                claim="The freestanding runtime ABI defines the runtime ABI calling layout.",
                status=EvidenceStatus.REPO_PREVIEW,
                origin=RevisionOrigin.CURRENT_WORKTREE,
                source_path="runtime/runtime_abi.hpp",
                capability_id=fixtures._COMPILER,
                target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
            ),
            fixtures._record(
                claim_key="source:runtime/runtime_abi.hpp#wrong-target",
                claim="The freestanding runtime ABI defines the runtime ABI calling layout.",
                status=EvidenceStatus.REPO_PREVIEW,
                origin=RevisionOrigin.CURRENT_WORKTREE,
                source_path="runtime/runtime_abi.hpp",
                capability_id=fixtures._RUNTIME,
                target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            ),
        )
        for record in cases:
            with self.subTest(claim_key=record.claim_key):
                draft = abi_backend.evaluate_abi_backend(
                    fixtures._bundle(record)
                ).draft_for(fixtures._RUNTIME)
                assert draft is not None
                self.assertFalse(draft.satisfied)

    def test_inventory_and_bootstrap_require_validated_bootstrap_scope(self) -> None:
        cases = (
            fixtures._record(
                claim_key="source:docs/bootstrap.md#not-run",
                claim=(
                    "The production dependency inventory is complete and an accepted "
                    "independent bootstrap path drives the build."
                ),
                status=EvidenceStatus.REPO_PREVIEW,
                origin=RevisionOrigin.CURRENT_WORKTREE,
                source_path="docs/bootstrap.md",
                verification_state=VerificationState.NOT_RUN,
                capability_id="capability-pipeline-bootstrap",
                target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            ),
            fixtures._record(
                claim_key="source:docs/bootstrap.md#wrong-scope",
                claim=(
                    "The production dependency inventory is complete and an accepted "
                    "independent bootstrap path drives the build."
                ),
                status=EvidenceStatus.REPO_PREVIEW,
                origin=RevisionOrigin.CURRENT_WORKTREE,
                source_path="docs/bootstrap.md",
                capability_id=fixtures._FRONTEND,
                target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
            ),
        )
        for record in cases:
            with self.subTest(claim_key=record.claim_key):
                t1 = abi_backend.evaluate_abi_backend(
                    fixtures._bundle(record)
                ).t1_independence
                self.assertFalse(t1.dependency_inventory_complete)
                self.assertFalse(t1.accepted_independent_bootstrap)
                self.assertFalse(t1.achieved)


class PublicApiCompatibilityTests(unittest.TestCase):
    def test_facade_reexports_moved_public_symbols(self) -> None:
        self.assertIs(
            abi_backend.ABI_BACKEND_CHECKLIST,
            abi_backend_catalog.ABI_BACKEND_CHECKLIST,
        )
        self.assertIs(abi_backend.AbiScope, abi_backend_types.AbiScope)
        self.assertIs(
            abi_backend.AbiBackendCapabilityKind,
            abi_backend_types.AbiBackendCapabilityKind,
        )
        self.assertIs(
            abi_backend.AbiBackendChecklistItem,
            abi_backend_types.AbiBackendChecklistItem,
        )
        self.assertIs(
            abi_backend.AbiBackendDomainDraft,
            abi_backend_results.AbiBackendDomainDraft,
        )
        self.assertIs(
            abi_backend.AbiBackendEvaluation,
            abi_backend_results.AbiBackendEvaluation,
        )
        self.assertIs(
            abi_backend.T1IndependenceAssessment,
            abi_backend_results.T1IndependenceAssessment,
        )
        self.assertIs(
            abi_backend.PrimitiveObjectFinding,
            abi_backend_results.PrimitiveObjectFinding,
        )

    def test_moved_types_keep_legacy_pickle_identity(self) -> None:
        public_types = (
            abi_backend.AbiScope,
            abi_backend.AbiBackendCapabilityKind,
            abi_backend.AbiBackendChecklistItem,
            abi_backend.AbiBackendDomainDraft,
            abi_backend.AbiBackendEvaluation,
            abi_backend.T1IndependenceAssessment,
            abi_backend.PrimitiveObjectFinding,
        )
        for public_type in public_types:
            with self.subTest(public_type=public_type.__name__):
                self.assertEqual(public_type.__module__, abi_backend.__name__)

        result = abi_backend.evaluate_abi_backend(fixtures._bundle())
        self.assertEqual(pickle.loads(pickle.dumps(result, protocol=4)), result)


if __name__ == "__main__":
    unittest.main()
