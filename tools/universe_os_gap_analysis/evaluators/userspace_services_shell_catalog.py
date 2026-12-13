"""Declarative capability catalog for userspace, services, and shell gates."""

from __future__ import annotations

from ..identifiers import StableId
from ..models import GapCategory
from .userspace_services_shell_types import (
    CapabilityKind,
    UserspaceChecklistItem,
    UserspaceGateGroup,
)

USERSPACE_CHECKLIST: tuple[UserspaceChecklistItem, ...] = (
    # Isolation: the process boundary and the facilities it mediates.
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-process-isolation"),
        name="Nebula-owned process and address-space isolation",
        gate_group=UserspaceGateGroup.ISOLATION,
        kind=CapabilityKind.PROCESS_BOUNDARY,
        markers=(
            "process isolation",
            "address-space isolation",
            "address space isolation",
            "process supervisor",
            "process model",
            "privilege separation",
            "syscall boundary",
            "nebula-owned process",
            "user process boundary",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.5", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned process/syscall boundary with address-space isolation "
             "and direct current implementation evidence, not a hosted control plane."),
        ),
        non_claims=(
            ("No Nebula-owned process/syscall boundary exists; hosted service-manager "
             "examples are not an OS process supervisor."),
        ),
        owner_area="Userspace & Isolation",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-sandbox"),
        name="Application sandboxing and confinement",
        gate_group=UserspaceGateGroup.ISOLATION,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "sandbox",
            "sandboxing",
            "confinement",
            "seccomp",
            "capability confinement",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.5", "10.6", "12.6"),
        acceptance_evidence=(
            ("An implemented sandbox/confinement mechanism enforced by the "
             "Nebula-owned process/capability boundary."),
        ),
        non_claims=("No application sandboxing or confinement mechanism exists.",),
        owner_area="Userspace & Isolation",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-ipc"),
        name="Inter-process communication",
        gate_group=UserspaceGateGroup.ISOLATION,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "ipc",
            "inter-process communication",
            "inter process communication",
            "message passing",
            "channel",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            ("An implemented IPC mechanism mediated by the Nebula-owned process "
             "and capability boundary."),
        ),
        non_claims=("No Nebula-owned inter-process communication mechanism exists.",),
        owner_area="Userspace & Isolation",
    ),
    # Userspace services, runtime, application model, and distribution.
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-filesystem-storage"),
        name="Filesystem and storage stack",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "filesystem",
            "file system",
            "storage stack",
            "storage service",
            "block storage",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned filesystem and storage stack with direct implementation "
             "evidence."),
        ),
        non_claims=("No Nebula-owned filesystem or storage stack exists.",),
        owner_area="System Services",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-network-stack"),
        name="Network stack",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "network stack",
            "networking stack",
            "network service",
            "tcp/ip stack",
            "socket layer",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            "A Nebula-owned network stack with direct implementation evidence.",
        ),
        non_claims=("No Nebula-owned network stack exists.",),
        owner_area="System Services",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-service-manager"),
        name="Service manager and supervision",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "service manager",
            "service supervision",
            "init system",
            "service isolation",
            "daemon supervision",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned service manager that supervises isolated OS services, "
             "not a hosted service-manager example."),
        ),
        non_claims=(
            ("Hosted service-manager examples are userspace control-plane examples, "
             "not an OS process supervisor or service isolation manager."),
        ),
        owner_area="System Services",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-identity-policy-time-config"),
        name="Identity, policy, time, and configuration services",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "identity service",
            "identity",
            "policy service",
            "policy engine",
            "time service",
            "timekeeping",
            "configuration service",
            "system configuration",
        ),
        authoritative_paths=("docs/universeos/kernel_boundary.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            ("Nebula-owned identity, policy, time, and configuration services with "
             "direct implementation evidence."),
        ),
        non_claims=(
            "No Nebula-owned identity, policy, time, or configuration services exist.",
        ),
        owner_area="System Services",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-user-runtime-command"),
        name="User runtime and command environment",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "user runtime",
            "userspace runtime",
            "command environment",
            "command-line environment",
            "process runtime",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.5", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned user runtime and command environment running above the "
             "process/syscall boundary with direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned user runtime or command environment exists; current CLI "
             "tools run on the host OS."),
        ),
        owner_area="Userspace Runtime",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-app-model-sdk"),
        name="Application model and developer SDK",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "application model",
            "app model",
            "developer sdk",
            "application sdk",
            "application api",
            "app api",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.5", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned application model and developer SDK targeting the "
             "isolated userspace platform with direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned application model or developer SDK for an isolated "
             "userspace platform exists."),
        ),
        owner_area="Userspace Runtime",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-app-distribution"),
        name="Application distribution",
        gate_group=UserspaceGateGroup.USERSPACE,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "application distribution",
            "app distribution",
            "app store",
            "package distribution",
            "software distribution",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.ECOSYSTEM,
        requirement_refs=("10.5", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned application distribution mechanism for the isolated "
             "userspace platform with direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned application distribution mechanism for an isolated "
             "userspace platform exists."),
        ),
        owner_area="Ecosystem",
    ),
    # Installation, update, rollback, backup, and recovery stay separate.
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-install-update-rollback"),
        name="Package installation, updates, and rollback",
        gate_group=UserspaceGateGroup.UPDATE_RECOVERY,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "package installation",
            "system install",
            "os update",
            "system update",
            "update service",
            "rollback",
            "atomic update",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned install/update/rollback mechanism for the OS platform "
             "with direct implementation evidence."),
        ),
        non_claims=(
            "No Nebula-owned OS install, update, or rollback mechanism exists.",
        ),
        owner_area="Update & Recovery",
    ),
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-backup-recovery"),
        name="Backup and recovery",
        gate_group=UserspaceGateGroup.UPDATE_RECOVERY,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "backup",
            "system recovery",
            "disaster recovery",
            "recovery mode",
            "restore",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.4", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned backup and recovery mechanism for the OS platform with "
             "direct implementation evidence."),
        ),
        non_claims=("No Nebula-owned backup or recovery mechanism exists.",),
        owner_area="Update & Recovery",
    ),
    # Product shell remains independent from the service and update groups.
    UserspaceChecklistItem(
        capability_id=StableId("capability-userspace-shell"),
        name="GUI, accessibility, and command shell foundations",
        gate_group=UserspaceGateGroup.SHELL,
        kind=CapabilityKind.USERSPACE_CAPABILITY,
        markers=(
            "gui shell",
            "graphical shell",
            "platform shell",
            "command shell",
            "accessibility shell",
            "accessibility",
            "desktop shell",
        ),
        authoritative_paths=("docs/universeos/architecture.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("10.5", "10.6", "12.6"),
        acceptance_evidence=(
            ("A Nebula-owned GUI/accessibility/command shell for the isolated "
             "userspace platform with direct implementation evidence."),
        ),
        non_claims=(
            ("No Nebula-owned GUI, accessibility, or command shell for an isolated "
             "userspace platform exists."),
        ),
        owner_area="Product Shell",
    ),
)
