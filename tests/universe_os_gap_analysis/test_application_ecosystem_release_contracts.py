"""Boundary and compatibility contracts for the split application evaluator."""

from __future__ import annotations

import pickle
import unittest

from tests.universe_os_gap_analysis import (
    test_application_ecosystem_release_evaluator as fixtures,
)
from tools.universe_os_gap_analysis.evaluators import (
    application_ecosystem_types as internal_types,
    application_maturity_catalog as maturity_catalog,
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
    RevisionOrigin,
    TargetLevel,
    VerificationState,
)


_CONTRACT_SUITES = "capability-release-contract-suites"
_T1 = TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM


class EvidenceAdmissionContractTests(unittest.TestCase):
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
