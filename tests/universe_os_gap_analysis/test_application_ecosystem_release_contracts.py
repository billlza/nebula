"""Boundary and compatibility contracts for the split application evaluator."""

from __future__ import annotations

import pickle
import unittest

from tests.universe_os_gap_analysis import (
    test_application_ecosystem_release_evaluator as fixtures,
)
from tools.universe_os_gap_analysis.evaluators import (
    application_ecosystem_types as internal_types,
)
from tools.universe_os_gap_analysis.evaluators import (
    application_maturity_catalog as maturity_catalog,
)
from tools.universe_os_gap_analysis.evaluators import (
    application_responsibility_catalog as responsibility_catalog,
)
from tools.universe_os_gap_analysis.evaluators.application_ecosystem_release import (
    APPLICATION_RESPONSIBILITIES,
    ECOSYSTEM_CHECKLIST,
    RELEASE_CHECKLIST,
    ApplicationEcosystemReleaseEvaluation,
    ApplicationEcosystemReleaseEvaluator,
    ApplicationResponsibilityDraft,
    ApplicationResponsibilityItem,
    CapabilityKind,
    MaturityChecklistItem,
    MaturityDomainDraft,
    ResponsibilityGroup,
    evaluate_application_ecosystem_release,
)
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    EvidenceStatus,
    Ownership,
    RevisionOrigin,
    TargetLevel,
    VerificationState,
)

_CONTRACT_SUITES = "capability-release-contract-suites"
_T1 = TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM


class EvidenceAdmissionContractTests(unittest.TestCase):
    def test_cli_ownership_and_scoped_lts_evidence_are_independent(self) -> None:
        capability = "capability-ecosystem-long-term-support"
        for key, suffix, matched in (
            ("00000000", "", False),
            ("00000000", " lts", True),
            ("lts", "", True),
        ):
            with self.subTest(key=key, suffix=suffix):
                record = fixtures._record(
                    claim_key=f"source:cli/{key}.nb",
                    claim=f"The cli tool subsystem entry.{suffix}",
                    status=EvidenceStatus.COMPILER_TOOLING_GA,
                    origin=RevisionOrigin.TAGGED_RELEASE,
                    ownership=Ownership.NEBULA_OWNED,
                    verification_state=VerificationState.NOT_RUN,
                )
                result = evaluate_application_ecosystem_release(fixtures._bundle(record))
                cli = result.responsibility_for("responsibility-app-cli-tools")
                assert cli is not None
                self.assertEqual(cli.ownership, Ownership.NEBULA_OWNED)
                self.assertEqual(cli.supporting_evidence_ids, (record.id,))
                draft = result.ecosystem_draft_for(capability)
                assert draft is not None
                self.assertEqual(
                    draft.supporting_evidence_ids, (record.id,) if matched else ()
                )
                self.assertEqual(draft.scoped_release_only, matched)
                self.assertEqual(draft.substrate_promotion_blocked, matched)
                self.assertFalse(draft.satisfied)
                self.assertIsNotNone(result.gap_for(capability))

    def test_explicit_cli_owner_precedes_rollout_text(self) -> None:
        for key, suffix in (("00000000", " rollout"), ("rollout", "")):
            for declared in (None, Ownership.NEBULA_OWNED):
                with self.subTest(key=key, suffix=suffix, owner=declared):
                    record = fixtures._record(
                        claim_key=f"source:cli/{key}.nb",
                        claim=f"The cli tool subsystem entry.{suffix}",
                        ownership=declared,
                    )
                    result = evaluate_application_ecosystem_release(
                        fixtures._bundle(record)
                    )
                    cli = result.responsibility_for("responsibility-app-cli-tools")
                    assert cli is not None
                    self.assertEqual(
                        cli.ownership, declared or Ownership.OPERATIONS_OWNED
                    )
                    self.assertTrue(cli.owner_from_evidence)

    def test_mixed_evidence_blocks_promotion_without_being_scoped_only(self) -> None:
        capability = "capability-release-release-smoke"
        scoped = fixtures._record(
            claim_key="source:release",
            claim="Linux backend SDK release smoke test.",
        )
        ordinary = fixtures._record(
            claim_key="source:tests",
            claim="Release smoke test coverage.",
        )
        for records in ((ordinary, scoped), (scoped, ordinary)):
            result = evaluate_application_ecosystem_release(fixtures._bundle(*records))
            draft = result.ecosystem_draft_for(capability)
            assert draft is not None
            self.assertCountEqual(draft.supporting_evidence_ids, (ordinary.id, scoped.id))
            self.assertTrue(draft.substrate_promotion_blocked)
            self.assertFalse(draft.scoped_release_only)
            self.assertFalse(draft.satisfied)
            self.assertIsNotNone(result.gap_for(capability))

    def test_unvalidated_or_inexact_evidence_cannot_close_gap(self) -> None:
        """Validated, current, exact capability/target scope is mandatory."""

        exact_scope = {
            "capability_id": _CONTRACT_SUITES,
            "target_level": _T1,
        }
        invalid_cases = (
            (
                "not-run",
                {**exact_scope, "verification_state": VerificationState.NOT_RUN},
            ),
            (
                "failed",
                {**exact_scope, "verification_state": VerificationState.FAILED},
            ),
            (
                "unavailable",
                {**exact_scope, "verification_state": VerificationState.UNAVAILABLE},
            ),
            (
                "wrong-capability",
                {
                    "capability_id": "capability-release-sanitizer-lanes",
                    "target_level": _T1,
                },
            ),
            (
                "wrong-target",
                {
                    "capability_id": _CONTRACT_SUITES,
                    "target_level": TargetLevel.T0_HOSTED_ADJACENCY,
                },
            ),
            ("empty-scope", {}),
            (
                "tagged-release",
                {**exact_scope, "origin": RevisionOrigin.TAGGED_RELEASE},
            ),
        )

        for label, overrides in invalid_cases:
            arguments = {
                "claim_key": f"workflow:contract-tests:{label}",
                "claim": "The contract test suite runs on four platforms.",
                "evidence_kind": EvidenceKind.TEST_EXECUTION,
                "origin": RevisionOrigin.CURRENT_WORKTREE,
                **overrides,
            }
            with self.subTest(label=label):
                record = fixtures._record(**arguments)
                result = evaluate_application_ecosystem_release(
                    fixtures._bundle(record)
                )
                draft = result.ecosystem_draft_for(_CONTRACT_SUITES)
                assert draft is not None
                self.assertFalse(draft.satisfied)
                self.assertIsNotNone(result.gap_for(_CONTRACT_SUITES))


class FacadeCompatibilityTests(unittest.TestCase):
    def test_facade_reexports_canonical_types_and_catalogs(self) -> None:
        facade_types = (
            ResponsibilityGroup,
            CapabilityKind,
            ApplicationResponsibilityItem,
            MaturityChecklistItem,
            ApplicationResponsibilityDraft,
            MaturityDomainDraft,
            ApplicationEcosystemReleaseEvaluation,
        )
        canonical_types = (
            internal_types.ResponsibilityGroup,
            internal_types.CapabilityKind,
            internal_types.ApplicationResponsibilityItem,
            internal_types.MaturityChecklistItem,
            internal_types.ApplicationResponsibilityDraft,
            internal_types.MaturityDomainDraft,
            internal_types.ApplicationEcosystemReleaseEvaluation,
        )
        for facade_type, canonical_type in zip(facade_types, canonical_types):
            self.assertIs(facade_type, canonical_type)

        self.assertIs(
            APPLICATION_RESPONSIBILITIES,
            responsibility_catalog.APPLICATION_RESPONSIBILITIES,
        )
        self.assertIs(ECOSYSTEM_CHECKLIST, maturity_catalog.ECOSYSTEM_CHECKLIST)
        self.assertIs(RELEASE_CHECKLIST, maturity_catalog.RELEASE_CHECKLIST)
        self.assertTrue(callable(ApplicationEcosystemReleaseEvaluator))
        self.assertTrue(callable(evaluate_application_ecosystem_release))

    def test_evaluation_pickle_keeps_legacy_public_path(self) -> None:
        legacy_module = (
            "tools.universe_os_gap_analysis.evaluators."
            "application_ecosystem_release"
        )
        for public_type in (
            ResponsibilityGroup,
            CapabilityKind,
            ApplicationResponsibilityItem,
            MaturityChecklistItem,
            ApplicationResponsibilityDraft,
            MaturityDomainDraft,
            ApplicationEcosystemReleaseEvaluation,
        ):
            self.assertEqual(public_type.__module__, legacy_module)

        result = evaluate_application_ecosystem_release(fixtures._EMPTY_BUNDLE)
        restored = pickle.loads(pickle.dumps(result, protocol=4))
        self.assertIs(type(restored), ApplicationEcosystemReleaseEvaluation)
        self.assertEqual(restored, result)
        catalogs = (
            APPLICATION_RESPONSIBILITIES,
            ECOSYSTEM_CHECKLIST,
            RELEASE_CHECKLIST,
        )
        self.assertEqual(pickle.loads(pickle.dumps(catalogs, protocol=4)), catalogs)


if __name__ == "__main__":
    unittest.main()
