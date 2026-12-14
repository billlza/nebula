"""Coverage and determinism tests for the userspace evaluator."""

from __future__ import annotations

import unittest

from tests.universe_os_gap_analysis.evidence_fixtures import (
    make_evidence_bundle as _bundle,
)
from tests.universe_os_gap_analysis.userspace_services_shell_fixtures import (
    make_evidence_record as _record,
)
from tools.universe_os_gap_analysis.claim_guard import guard_evidence
from tools.universe_os_gap_analysis.evaluators.userspace_services_shell import (
    USERSPACE_CHECKLIST,
    ProcessBoundaryStrength,
    UserspaceServicesShellEvaluator,
    evaluate_userspace_services_shell,
)
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    EvidenceStatus,
    Ownership,
)


class CoverageAndDeterminismTests(unittest.TestCase):
    def test_all_thirteen_domains_are_drafted(self) -> None:
        bundle = _bundle(
            _record(
                claim_key="source:docs/universeos/kernel_boundary.md",
                claim="No userspace platform exists.",
            )
        )
        result = evaluate_userspace_services_shell(bundle)
        drafted = {str(d.domain.id) for d in result.domain_drafts}
        expected = {str(item.capability_id) for item in USERSPACE_CHECKLIST}
        self.assertEqual(drafted, expected)
        self.assertEqual(len(drafted), len(USERSPACE_CHECKLIST))

    def test_required_domains_are_covered(self) -> None:
        """Every Requirement 10.4/10.5 concept appears in the checklist markers."""

        required_keywords = (
            "filesystem",
            "storage",
            "network",
            "service manager",
            "identity",
            "policy",
            "time",
            "configuration",
            "installation",
            "update",
            "rollback",
            "backup",
            "recovery",
            "user runtime",
            "command",
            "application model",
            "gui",
            "accessibility",
            "sandbox",
            "distribution",
            "sdk",
        )
        all_markers = "\n".join(
            marker for item in USERSPACE_CHECKLIST for marker in item.markers
        ).lower()
        for keyword in required_keywords:
            self.assertIn(keyword, all_markers, msg=f"missing coverage for {keyword}")

    def test_evaluation_is_order_independent(self) -> None:
        records = (
            _record(
                claim_key="nonclaim:docs/universeos/kernel_boundary.md",
                claim="No process isolation exists.",
                status=EvidenceStatus.UNSUPPORTED,
                evidence_kind=EvidenceKind.NON_CLAIM,
            ),
            _record(
                claim_key="example:hosted-filesystem",
                claim="A hosted filesystem runs on the host OS.",
                status=EvidenceStatus.BACKEND_SDK_GA,
                evidence_kind=EvidenceKind.EXAMPLE,
                ownership=Ownership.HOST_OWNED,
                source_path="examples/fs/main.nb",
            ),
            _record(
                claim_key="source:docs/universeos/architecture.md",
                claim="No GUI shell or accessibility shell exists.",
                source_path="docs/universeos/architecture.md",
            ),
        )
        forward = evaluate_userspace_services_shell(_bundle(*records))
        reverse = evaluate_userspace_services_shell(_bundle(*reversed(records)))
        self.assertEqual(
            [str(g.id) for g in forward.gaps], [str(g.id) for g in reverse.gaps]
        )
        self.assertEqual(
            forward.process_boundary_strength, reverse.process_boundary_strength
        )

    def test_uses_provided_guarded_evidence(self) -> None:
        bundle = _bundle(
            _record(
                claim_key="source:docs/universeos/kernel_boundary.md",
                claim="No userspace platform exists.",
            )
        )
        guarded = guard_evidence(bundle)
        result = UserspaceServicesShellEvaluator().evaluate(bundle, guarded)
        self.assertEqual(
            result.process_boundary_strength, ProcessBoundaryStrength.ABSENT
        )


if __name__ == "__main__":
    unittest.main()
