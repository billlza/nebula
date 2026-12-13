"""Declarative capability catalog for memory/concurrency/safety evaluation."""

from __future__ import annotations

from ..models import GapCategory, TargetLevel
from .memory_concurrency_specs import (
    _PARENT_T1,
    _PARENT_T2,
    CONCURRENCY_CAPABILITY_ID,
    HARDWARE_LOWLEVEL_CAPABILITY_ID,
    MEMORY_STORAGE_CAPABILITY_ID,
    OWNERSHIP_CAPABILITY_ID,
    SCHEDULER_INDEPENDENT_CAPABILITY_ID,
    UNSAFE_FFI_CAPABILITY_ID,
)
from .memory_concurrency_types import CapabilityKind, MemorySafetyChecklistItem

MEMORY_SAFETY_CHECKLIST: tuple[MemorySafetyChecklistItem, ...] = (
    MemorySafetyChecklistItem(
        capability_id=MEMORY_STORAGE_CAPABILITY_ID,
        name="Memory storage, lifetime, and allocation-failure semantics",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        parent_capability_id=_PARENT_T1,
        kind=CapabilityKind.NORMATIVE_MODEL,
        markers=(
            "stack",
            "region",
            "heap",
            "static storage",
            "storage duration",
            "promotion",
            "initialization",
            "destruction",
            "allocator failure",
            "allocation failure",
            "raw memory",
            "resource lifetime",
            "resource-lifetime",
        ),
        authoritative_paths=("spec/region_semantics.md", "spec/language_core.md"),
        unsatisfied_category=GapCategory.LANGUAGE,
        requirement_refs=("6.1",),
        acceptance_evidence=(
            ("A normative specification of stack/region/heap/static storage, "
             "promotion, initialization, destruction, allocator-failure, raw-memory, "
             "and resource-lifetime semantics with direct implementation evidence."),
        ),
        non_claims=(
            ("Explicit region semantics do not yet constitute a normative, "
             "target-layout-complete storage and resource-lifetime model."),
        ),
        owner_area="Language & Safety",
    ),
    MemorySafetyChecklistItem(
        capability_id=OWNERSHIP_CAPABILITY_ID,
        name="Normative move, borrow, lifetime, and aliasing model",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        parent_capability_id=_PARENT_T1,
        kind=CapabilityKind.NORMATIVE_MODEL,
        markers=(
            "move",
            "borrow",
            "lifetime",
            "aliasing",
            "alias",
            "ownership",
            "exclusivity",
            "rep x owner",
            "rep × owner",
        ),
        authoritative_paths=("spec/rep_owner_model.md", "spec/safety_contract.md"),
        unsatisfied_category=GapCategory.LANGUAGE,
        requirement_refs=("6.2",),
        acceptance_evidence=(
            ("A normative move/borrow/lifetime/aliasing model, not merely Rep x Owner "
             "inference or conservative borrow assistance, with direct implementation "
             "evidence."),
        ),
        non_claims=(
            ("Current Rep x Owner inference and borrow assistance do not constitute a "
             "normative move/borrow/lifetime/aliasing model."),
        ),
        owner_area="Language & Safety",
    ),
    MemorySafetyChecklistItem(
        capability_id=CONCURRENCY_CAPABILITY_ID,
        name="Concurrency, atomics, ordering, and data-race model",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        parent_capability_id=_PARENT_T1,
        kind=CapabilityKind.NORMATIVE_MODEL,
        markers=(
            "thread",
            "task",
            "actor",
            "structured concurrency",
            "interruption",
            "atomic",
            "memory ordering",
            "data race",
            "data-race",
            "interrupt safety",
            "synchronization",
            "mutex",
        ),
        authoritative_paths=("spec/language_core.md", "spec/safety_contract.md"),
        unsatisfied_category=GapCategory.LANGUAGE,
        requirement_refs=("6.3",),
        acceptance_evidence=(
            ("A normative concurrency model covering threads, tasks, actors, "
             "structured concurrency, interruption, atomics, memory ordering, "
             "data-race freedom, interrupt safety, and synchronization primitives."),
        ),
        non_claims=(
            ("No normative atomics, memory-ordering, or data-race-freedom model is "
             "defined; interrupt safety and synchronization primitives are unspecified."),
        ),
        owner_area="Language & Safety",
    ),
    MemorySafetyChecklistItem(
        capability_id=SCHEDULER_INDEPENDENT_CAPABILITY_ID,
        name="Scheduler-independent concurrency implementation",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        parent_capability_id=_PARENT_T2,
        kind=CapabilityKind.SCHEDULER_INDEPENDENT,
        markers=(
            "async",
            "await",
            "future",
            "task",
            "scheduler",
            "cooperative",
            "concurrency runtime",
        ),
        authoritative_paths=("runtime/nebula_runtime.hpp", "spec/language_core.md"),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("6.4",),
        acceptance_evidence=(
            ("A scheduler-independent concurrency implementation that does not depend "
             "on the hosted cooperative runtime."),
        ),
        non_claims=(
            ("Current async depends on the hosted single-threaded cooperative runtime; "
             "there is no scheduler-independent concurrency implementation."),
        ),
        owner_area="Runtime & Concurrency",
    ),
    MemorySafetyChecklistItem(
        capability_id=UNSAFE_FFI_CAPABILITY_ID,
        name="Unsafe, FFI, and raw-pointer boundary semantics",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        parent_capability_id=_PARENT_T1,
        kind=CapabilityKind.LOW_LEVEL_BOUNDARY,
        markers=(
            "unsafe block",
            "unsafe function",
            "unsafe fn",
            "unsafe",
            "ffi",
            "foreign function",
            "raw pointer",
            "extern",
            "privilege transition",
        ),
        authoritative_paths=("spec/safety_contract.md", "spec/interop_c_abi.md"),
        unsatisfied_category=GapCategory.LANGUAGE,
        requirement_refs=("6.5", "6.6"),
        acceptance_evidence=(
            ("Normative unsafe-block/function, FFI-boundary, raw-pointer, and "
             "privilege-transition semantics with direct implementation evidence, "
             "including every disclosed opaque/dynamic/FFI/unsafe exclusion."),
        ),
        non_claims=(
            ("Unsafe and FFI boundaries lack a normative low-level semantic contract; "
             "raw-pointer and privilege-transition semantics are unspecified."),
        ),
        owner_area="Language & Safety",
    ),
    MemorySafetyChecklistItem(
        capability_id=HARDWARE_LOWLEVEL_CAPABILITY_ID,
        name="Volatile, MMIO, intrinsic, and inline-assembly primitives",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        parent_capability_id=_PARENT_T2,
        kind=CapabilityKind.LOW_LEVEL_BOUNDARY,
        markers=(
            "volatile",
            "mmio",
            "memory-mapped",
            "memory mapped",
            "intrinsic",
            "inline assembly",
            "inline asm",
            "privileged instruction",
            "privilege level",
        ),
        authoritative_paths=("spec/abi_layout.md", "spec/safety_contract.md"),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("6.5",),
        acceptance_evidence=(
            ("Implemented volatile access, MMIO, intrinsics, inline assembly, and "
             "privilege-transition primitives suitable for hardware-safe code."),
        ),
        non_claims=(
            ("Volatile access, MMIO, intrinsics, inline assembly, and privilege "
             "transitions are documented gaps with no implementation evidence."),
        ),
        owner_area="Freestanding Runtime",
    ),
)


__all__ = ["MEMORY_SAFETY_CHECKLIST"]
