"""Requirement 10.3 kernel resource-management subsystem catalog."""

from __future__ import annotations

from ..identifiers import StableId
from .kernel_hardware_driver_types import (
    _DOC_KERNEL_BOUNDARY,
    _DOC_READINESS,
    CapabilityAspect,
    SubsystemChecklistItem,
)

_KERNEL_ITEMS: tuple[SubsystemChecklistItem, ...] = (
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-entry"),
        name="Kernel entry",
        aspect=CapabilityAspect.KERNEL,
        markers=("kernel entry", "kernel main", "boot handoff", "kernel start", "kmain"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY, _DOC_READINESS),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a kernel entry path that receives "
             "control and establishes early runtime invariants."),
        ),
        non_claims=("No kernel entry path exists.",),
        owner_area="Kernel",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-panic"),
        name="Kernel panic path",
        aspect=CapabilityAspect.KERNEL,
        markers=("kernel panic", "panic path", "abort", "trap handler panic", "halt on panic"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a freestanding panic/abort path "
             "without hosted unwind or C++ runtime dependencies."),
        ),
        non_claims=("No freestanding kernel panic path exists.",),
        owner_area="Kernel",
        dependency_criticality=2,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-synchronization"),
        name="Kernel synchronization",
        aspect=CapabilityAspect.KERNEL,
        markers=("kernel synchronization", "spinlock", "kernel lock", "kernel mutex", "critical section"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of kernel synchronization primitives "
             "(spinlocks/locks) safe for interrupt and multiprocessor contexts."),
        ),
        non_claims=("No kernel synchronization primitives exist.",),
        owner_area="Kernel",
        dependency_criticality=2,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-scheduler"),
        name="Scheduler",
        aspect=CapabilityAspect.KERNEL,
        markers=("kernel scheduler", "scheduler", "run queue", "preemptive scheduling", "task scheduling"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a kernel scheduler selecting "
             "execution contexts, backed by timer and context-switch support."),
        ),
        non_claims=(
            ("No kernel scheduler exists; hosted service-manager examples are not "
             "scheduler evidence."),
        ),
        owner_area="Kernel",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-context-switch"),
        name="Context switching",
        aspect=CapabilityAspect.KERNEL,
        markers=("context switch", "context frame", "register save", "task switch", "save/restore"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of context-frame save/restore and "
             "context switching between execution contexts."),
        ),
        non_claims=("No context-switching implementation exists.",),
        owner_area="Kernel",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-syscall-dispatch"),
        name="Syscall dispatch",
        aspect=CapabilityAspect.KERNEL,
        markers=("syscall dispatch", "syscall", "system call", "syscall number", "syscall entry"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a syscall dispatch path validating "
             "syscall numbers, ABI version, and argument layout."),
        ),
        non_claims=("No syscall ABI or dispatch implementation exists.",),
        owner_area="Kernel",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-capability-enforcement"),
        name="Capability enforcement",
        aspect=CapabilityAspect.KERNEL,
        markers=("capability enforcement", "capability handle", "capability check", "ambient authority", "privileged operation"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of capability handles mediating access "
             "to kernel objects and privileged operations."),
        ),
        non_claims=("No kernel capability model or enforcement exists.",),
        owner_area="Kernel",
        dependency_criticality=2,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-ipc"),
        name="IPC",
        aspect=CapabilityAspect.KERNEL,
        markers=("ipc", "inter-process communication", "message passing", "kernel channel", "endpoint"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a kernel IPC mechanism between "
             "isolated contexts."),
        ),
        non_claims=("No kernel IPC implementation exists.",),
        owner_area="Kernel",
        dependency_criticality=2,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-process-model"),
        name="Process model",
        aspect=CapabilityAspect.KERNEL,
        markers=("process model", "process table", "kernel process", "process creation", "process control block"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a kernel process model with process "
             "lifecycle management."),
        ),
        non_claims=("No kernel process model exists.",),
        owner_area="Kernel",
        dependency_criticality=2,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-thread-model"),
        name="Thread model",
        aspect=CapabilityAspect.KERNEL,
        markers=("thread model", "kernel thread", "thread control block", "thread creation", "kthread"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a kernel thread model with thread "
             "lifecycle management."),
        ),
        non_claims=("No kernel thread model exists.",),
        owner_area="Kernel",
        dependency_criticality=2,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-address-space-isolation"),
        name="Address-space isolation",
        aspect=CapabilityAspect.KERNEL,
        markers=("address-space isolation", "address space isolation", "process isolation", "memory isolation", "user/kernel separation"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of enforced address-space isolation "
             "between kernel and user contexts."),
        ),
        non_claims=("No address-space isolation implementation exists.",),
        owner_area="Kernel",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-kernel-resource-accounting"),
        name="Resource accounting",
        aspect=CapabilityAspect.KERNEL,
        markers=("resource accounting", "resource quota", "memory accounting", "cpu accounting", "usage tracking"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.3", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of kernel resource accounting and "
             "quota enforcement."),
        ),
        non_claims=("No kernel resource accounting implementation exists.",),
        owner_area="Kernel",
        dependency_criticality=1,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
)
