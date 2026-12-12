"""Closed marker vocabularies and capability identifiers for safety evaluation."""

from __future__ import annotations

from typing import Mapping

from ..identifiers import StableId


# Parent target-level umbrella capabilities from the shared catalog.
_PARENT_T1 = StableId("capability-t1-language-platform")
_PARENT_T2 = StableId("capability-t2-freestanding-substrate")

MEMORY_STORAGE_CAPABILITY_ID = StableId("capability-memory-storage-model")
OWNERSHIP_CAPABILITY_ID = StableId("capability-ownership-borrow-model")
CONCURRENCY_CAPABILITY_ID = StableId("capability-concurrency-model")
SCHEDULER_INDEPENDENT_CAPABILITY_ID = StableId(
    "capability-scheduler-independent-concurrency"
)
UNSAFE_FFI_CAPABILITY_ID = StableId("capability-unsafe-ffi-boundary")
HARDWARE_LOWLEVEL_CAPABILITY_ID = StableId(
    "capability-hardware-lowlevel-primitives"
)


# Plain substring matching is deliberate: it is deterministic and order
# independent. The normative vocabulary stays narrow so assistance cannot be
# upgraded into a formal ownership or concurrency model.
_NORMATIVE_MODEL_MARKERS: tuple[str, ...] = (
    "normative",
    "formal model",
    "formally specified",
    "formal semantics",
    "borrow checker",
    "move semantics model",
    "lifetime model",
    "aliasing model",
    "alias model",
    "memory model",
    "happens-before",
    "data-race freedom",
    "data race freedom",
)

_OWNERSHIP_ASSISTANCE_MARKERS: tuple[str, ...] = (
    "rep x owner",
    "rep × owner",
    "rep×owner",
    "rep-owner",
    "rep owner",
    "borrow assist",
    "borrow assistance",
    "ownership inference",
    "exclusivity assist",
    "conservative borrow",
    "conservative exclusivity",
)

_SCHEDULER_INDEPENDENT_MARKERS: tuple[str, ...] = (
    "scheduler-independent",
    "scheduler independent",
    "preemptive scheduler",
    "preemptive scheduling",
    "kernel scheduler",
    "independent scheduler",
    "native thread scheduler",
    "os thread scheduler",
)

_HOSTED_COOPERATIVE_MARKERS: tuple[str, ...] = (
    "hosted cooperative",
    "cooperative runtime",
    "cooperative async",
    "hosted async",
    "single-threaded cooperative",
    "single threaded cooperative",
    "cooperative scheduler",
    "hosted runtime async",
)

# Disclosed exclusions are propagated verbatim onto matching gaps. Trust-audit
# owns rejection of undisclosed exclusions; this vocabulary only classifies the
# disclosure text already carried by an evidence record.
_EXCLUSION_MARKERS: Mapping[str, tuple[str, ...]] = {
    "opaque": ("opaque",),
    "dynamic": ("dynamic dispatch", "dynamic boundary", "dynamic"),
    "ffi": ("ffi", "foreign function", "foreign-function"),
    "unsafe": ("unsafe",),
}


__all__ = [
    "CONCURRENCY_CAPABILITY_ID",
    "HARDWARE_LOWLEVEL_CAPABILITY_ID",
    "MEMORY_STORAGE_CAPABILITY_ID",
    "OWNERSHIP_CAPABILITY_ID",
    "SCHEDULER_INDEPENDENT_CAPABILITY_ID",
    "UNSAFE_FFI_CAPABILITY_ID",
]
