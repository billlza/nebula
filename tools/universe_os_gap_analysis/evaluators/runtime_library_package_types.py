"""Public value types for the runtime/library/package evaluator.

The compatibility facade re-exports these exact objects.  Their qualified
module names remain bound to that facade so existing reflection and pickle
consumers retain the historical serialization contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from ..identifiers import ReferenceId, StableId, reference
from ..models import (
    CapabilityDomain,
    ClosedStrEnum,
    EvidenceStatus,
    GapCategory,
    GapEntry,
    TargetLevel,
)
from ..public_api_compat import bind_public_type


class LibraryLayer(ClosedStrEnum):
    """The three separated library layers kept distinct by Requirement 8.3."""

    FUTURE_CORE = "FutureCore"
    HOSTED_STD = "HostedStd"
    FUTURE_SYSTEM = "FutureSystem"


class RuntimeAspect(ClosedStrEnum):
    """Runtime aspects assessed by Requirement 8.1."""

    HOSTED_RUNTIME_SERVICES = "HostedRuntimeServices"
    FREESTANDING_STARTUP = "FreestandingStartup"
    STATIC_INITIALIZATION = "StaticInitialization"
    PANIC_BEHAVIOR = "PanicBehavior"
    ALLOCATION_HOOKS = "AllocationHooks"
    TERMINATION = "Termination"
    UNWINDING = "Unwinding"
    EXCEPTION_POLICY = "ExceptionPolicy"
    RUNTIME_ABI = "RuntimeAbi"


class StdAssessmentDimension(ClosedStrEnum):
    """The six ``std`` assessment dimensions of Requirement 8.2."""

    API_COVERAGE = "ApiCoverage"
    HOST_DEPENDENCY = "HostDependency"
    ALLOCATION_BEHAVIOR = "AllocationBehavior"
    PLATFORM_COVERAGE = "PlatformCoverage"
    STABILITY = "Stability"
    VERIFICATION = "Verification"


class PackageFacet(ClosedStrEnum):
    """Package-system facets assessed by Requirement 8.5."""

    MANIFEST = "Manifest"
    WORKSPACE = "Workspace"
    LOCK = "Lock"
    LOCAL_REGISTRY = "LocalRegistry"
    HOSTED_REGISTRY = "HostedRegistry"
    GIT_DEPENDENCY = "GitDependency"
    NATIVE_DEPENDENCY = "NativeDependency"
    REPRODUCIBILITY = "Reproducibility"
    SIGNING = "Signing"
    VULNERABILITY_RESPONSE = "VulnerabilityResponse"
    COMPATIBILITY = "Compatibility"
    OFFLINE_OPERATION = "OfflineOperation"


class CapabilityKind(Enum):
    """The classification rule a checklist item applies."""

    HOSTED_PRESENT = "hosted_present"
    FREESTANDING_IMPL = "freestanding_impl"
    ASSESSMENT = "assessment"
    FUTURE_LAYER = "future_layer"
    PACKAGE_FACET = "package_facet"


@dataclass(frozen=True, slots=True)
class RuntimeLibraryChecklistItem:
    """One declarative capability check for runtime/library/package assessment."""

    capability_id: StableId
    name: str
    target_level: TargetLevel
    parent_capability_id: StableId
    kind: CapabilityKind
    markers: tuple[str, ...]
    authoritative_paths: tuple[str, ...]
    unsatisfied_category: GapCategory
    requirement_refs: tuple[str, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    owner_area: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability_id", StableId(self.capability_id))
        object.__setattr__(
            self, "parent_capability_id", StableId(self.parent_capability_id)
        )
        if not self.name.strip():
            raise ValueError("checklist name must not be empty")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.kind, CapabilityKind):
            raise TypeError("kind must be a CapabilityKind")
        if not isinstance(self.unsatisfied_category, GapCategory):
            raise TypeError("unsatisfied_category must be a GapCategory")
        for name in (
            "markers",
            "authoritative_paths",
            "requirement_refs",
            "acceptance_evidence",
        ):
            value = tuple(getattr(self, name))
            if not value:
                raise ValueError(f"{name} must not be empty")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "non_claims", tuple(self.non_claims))
        if not self.owner_area.strip():
            raise ValueError("owner_area must not be empty")


@dataclass(frozen=True, slots=True, kw_only=True)
class RuntimeLibraryDomainDraft:
    """A per-capability draft: domain, observed evidence, and classification."""

    domain: CapabilityDomain
    observed_status: EvidenceStatus
    supporting_evidence_ids: tuple[ReferenceId, ...]
    preview_statuses: tuple[EvidenceStatus, ...]
    limitations: tuple[str, ...]
    satisfied: bool
    gap_id: ReferenceId | None

    def __post_init__(self) -> None:
        if not isinstance(self.domain, CapabilityDomain):
            raise TypeError("domain must be a CapabilityDomain")
        object.__setattr__(
            self,
            "supporting_evidence_ids",
            tuple(
                sorted(
                    {reference(value) for value in self.supporting_evidence_ids},
                    key=str,
                )
            ),
        )
        object.__setattr__(self, "preview_statuses", tuple(self.preview_statuses))
        object.__setattr__(self, "limitations", tuple(self.limitations))
        if not isinstance(self.satisfied, bool):
            raise TypeError("satisfied must be a bool")
        if self.gap_id is not None:
            object.__setattr__(self, "gap_id", reference(self.gap_id))


_LAYER_CAPABILITY_IDS: Mapping[LibraryLayer, StableId] = {
    LibraryLayer.FUTURE_CORE: StableId("capability-library-layer-future-core"),
    LibraryLayer.HOSTED_STD: StableId("capability-library-layer-hosted-std"),
    LibraryLayer.FUTURE_SYSTEM: StableId("capability-library-layer-future-system"),
}


@dataclass(frozen=True, slots=True)
class RuntimeLibraryEvaluation:
    """Evaluator output: domain drafts, gaps, and preserved preview statuses."""

    domain_drafts: tuple[RuntimeLibraryDomainDraft, ...]
    gaps: tuple[GapEntry, ...]
    preserved_preview_statuses: tuple[EvidenceStatus, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "domain_drafts",
            tuple(sorted(self.domain_drafts, key=lambda draft: str(draft.domain.id))),
        )
        object.__setattr__(
            self, "gaps", tuple(sorted(self.gaps, key=lambda gap: str(gap.id)))
        )
        object.__setattr__(
            self,
            "preserved_preview_statuses",
            tuple(
                sorted(
                    set(self.preserved_preview_statuses),
                    key=lambda status: status.value,
                )
            ),
        )

    def draft_for(self, capability_id: str) -> RuntimeLibraryDomainDraft | None:
        target = str(capability_id)
        for draft in self.domain_drafts:
            if str(draft.domain.id) == target:
                return draft
        return None

    def gap_for(self, capability_id: str) -> GapEntry | None:
        target = str(capability_id)
        for gap in self.gaps:
            if target in {str(ref) for ref in gap.domain_ids}:
                return gap
        return None

    def layer_domain_ids(self) -> Mapping[LibraryLayer, str]:
        """Return the distinct domain IDs of the three library layers."""

        return {
            LibraryLayer.FUTURE_CORE: str(
                _LAYER_CAPABILITY_IDS[LibraryLayer.FUTURE_CORE]
            ),
            LibraryLayer.HOSTED_STD: str(
                _LAYER_CAPABILITY_IDS[LibraryLayer.HOSTED_STD]
            ),
            LibraryLayer.FUTURE_SYSTEM: str(
                _LAYER_CAPABILITY_IDS[LibraryLayer.FUTURE_SYSTEM]
            ),
        }


_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.runtime_library_package"
for _public_type in (
    LibraryLayer,
    RuntimeAspect,
    StdAssessmentDimension,
    PackageFacet,
    CapabilityKind,
    RuntimeLibraryChecklistItem,
    RuntimeLibraryDomainDraft,
    RuntimeLibraryEvaluation,
):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = [
    "CapabilityKind",
    "LibraryLayer",
    "PackageFacet",
    "RuntimeAspect",
    "RuntimeLibraryChecklistItem",
    "RuntimeLibraryDomainDraft",
    "RuntimeLibraryEvaluation",
    "StdAssessmentDimension",
]
