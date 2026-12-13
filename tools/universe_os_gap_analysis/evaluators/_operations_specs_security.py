"""Declarative security capability specifications."""

from __future__ import annotations

from ..identifiers import StableId
from ..models import GapCategory, TargetLevel
from ._operations_types import (
    AssessmentScope,
    OperationsChecklistItem,
    OperationsGroup,
)

SECURITY_CHECKLIST: tuple[OperationsChecklistItem, ...] = (
    # Compiler / hosted scope (Requirement 9.3).
    OperationsChecklistItem(
        capability_id=StableId("capability-security-compiler-supply-chain"),
        name="Compiler supply chain and artifact integrity",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        markers=(
            "supply chain",
            "supply-chain",
            "artifact integrity",
            "sbom",
            "provenance",
            "attestation",
        ),
        authoritative_paths=(".github/workflows/release.yml", "tests/README.md"),
        unsatisfied_category=GapCategory.VERIFICATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("Compiler supply-chain controls and artifact-integrity evidence (SBOM, "
             "provenance, attestation) with direct current implementation evidence."),
        ),
        non_claims=(
            ("Compiler supply-chain evidence is scoped to hosted tooling releases and "
             "cannot raise OS-substrate security maturity."),
        ),
        owner_area="Release Engineering",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-package-trust"),
        name="Package trust and signing",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        markers=(
            "package trust",
            "package signing",
            "signed package",
            "signature verification",
            "package provenance",
        ),
        authoritative_paths=("docs/official_package_tiering.md",),
        unsatisfied_category=GapCategory.ECOSYSTEM,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("Package trust and signature-verification controls with direct current "
             "implementation evidence."),
        ),
        non_claims=(
            "Package trust controls are scoped to the hosted package ecosystem.",
        ),
        owner_area="Ecosystem",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-unsafe-audit"),
        name="Unsafe-usage audit",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.COMPILER_HOSTED,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        markers=(
            "unsafe audit",
            "unsafe review",
            "unsafe usage audit",
            "audit of unsafe",
            "unsafe accounting",
        ),
        authoritative_paths=("spec/safety_contract.md",),
        unsatisfied_category=GapCategory.VERIFICATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("An unsafe-usage audit that enumerates and reviews unsafe boundaries "
             "with direct current implementation evidence."),
        ),
        non_claims=(
            "No systematic unsafe-usage audit is demonstrated for the toolchain.",
        ),
        owner_area="Language & Safety",
    ),
    # OS-substrate scope (Requirement 9.3).
    OperationsChecklistItem(
        capability_id=StableId("capability-security-capability-enforcement"),
        name="Capability-based security enforcement",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        markers=(
            "capability security",
            "capability enforcement",
            "capability-based security",
            "capability model",
            "capability boundary",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("A Nebula-owned capability-based security enforcement mechanism with "
             "direct implementation evidence."),
        ),
        non_claims=("No Nebula-owned capability enforcement mechanism exists.",),
        owner_area="Boot & Kernel",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-isolation-privilege"),
        name="Process isolation and privilege separation",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T4_ISOLATED_USERSPACE_PLATFORM,
        markers=(
            "process isolation",
            "privilege separation",
            "privilege boundary",
            "least privilege",
            "privilege isolation",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("Nebula-owned process isolation and privilege separation enforced by an "
             "OS boundary with direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned process isolation or privilege-separation boundary "
             "exists."),
        ),
        owner_area="Userspace & Isolation",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-secure-boot"),
        name="Secure / verified boot",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        markers=(
            "secure boot",
            "verified boot",
            "measured boot",
            "boot attestation",
            "trusted boot",
        ),
        authoritative_paths=("docs/universeos/qemu_boot_hello.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("A secure/verified boot chain owned by Nebula with direct implementation "
             "evidence."),
        ),
        non_claims=(
            "No linked, bootable image exists, so no secure/verified boot exists.",
        ),
        owner_area="Boot & Kernel",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-secret-crypto-lifecycle"),
        name="Secret and cryptographic key lifecycle",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T5_OPERABLE_UNIVERSE_OS,
        markers=(
            "secret lifecycle",
            "secret management",
            "key management",
            "crypto lifecycle",
            "cryptographic lifecycle",
            "key rotation",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("A Nebula-owned secret and cryptographic key lifecycle (provisioning, "
             "rotation, revocation) with direct implementation evidence."),
        ),
        non_claims=(
            "No Nebula-owned OS secret or cryptographic key lifecycle exists.",
        ),
        owner_area="Security Operations",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-update-rollback"),
        name="Secure update and rollback protection",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T5_OPERABLE_UNIVERSE_OS,
        markers=(
            "secure update",
            "update rollback",
            "signed update",
            "rollback protection",
            "anti-rollback",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("A Nebula-owned secure update mechanism with rollback protection and "
             "direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned OS secure-update or rollback-protection mechanism "
             "exists."),
        ),
        owner_area="Security Operations",
    ),
    OperationsChecklistItem(
        capability_id=StableId("capability-security-incident-response"),
        name="Incident response",
        group=OperationsGroup.SECURITY,
        scope=AssessmentScope.OS_SUBSTRATE,
        target_level=TargetLevel.T5_OPERABLE_UNIVERSE_OS,
        markers=(
            "incident response",
            "incident handling",
            "security response",
            "vulnerability response",
            "security incident",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.ECOSYSTEM,
        requirement_refs=("9.3",),
        acceptance_evidence=(
            ("An operable incident-response capability for the OS platform with "
             "direct implementation/process evidence."),
        ),
        non_claims=(
            ("No OS-platform incident-response capability is demonstrated for a "
             "Nebula-owned substrate."),
        ),
        owner_area="Security Operations",
    ),
)


__all__ = ["SECURITY_CHECKLIST"]
