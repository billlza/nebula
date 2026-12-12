"""Immutable classification and checklist types for ABI/backend evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..identifiers import StableId
from ..models import ClosedStrEnum, GapCategory, TargetLevel
from ..public_api_compat import bind_public_type


class AbiScope(ClosedStrEnum):
    """The seven distinct ABI scopes assessed by Requirement 7.2."""

    HOSTED_C_ABI = "HostedCAbi"
    COMPILER_ABI = "CompilerAbi"
    RUNTIME_ABI = "RuntimeAbi"
    BOOT_ABI = "BootAbi"
    SYSCALL_ABI = "SyscallAbi"
    DRIVER_ABI = "DriverAbi"
    PACKAGE_ABI = "PackageAbi"


class AbiBackendCapabilityKind(Enum):
    """The classification rule a checklist item applies."""

    ABI_HOSTED = "abi_hosted"
    ABI_FREESTANDING = "abi_freestanding"
    PIPELINE_IMPLEMENTED = "pipeline_implemented"
    PIPELINE_INDEPENDENCE = "pipeline_independence"


@dataclass(frozen=True, slots=True)
class AbiBackendChecklistItem:
    """One declarative capability check for the ABI/backend domain."""

    capability_id: StableId
    name: str
    target_level: TargetLevel
    parent_capability_id: StableId
    kind: AbiBackendCapabilityKind
    scope: AbiScope | None
    markers: tuple[str, ...]
    authoritative_paths: tuple[str, ...]
    unsatisfied_category: GapCategory
    requirement_refs: tuple[str, ...]
    acceptance_evidence: tuple[str, ...]
    non_claims: tuple[str, ...]
    owner_area: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "capability_id", StableId(self.capability_id))
        object.__setattr__(self, "parent_capability_id", StableId(self.parent_capability_id))
        if not self.name.strip():
            raise ValueError("checklist name must not be empty")
        if not isinstance(self.target_level, TargetLevel):
            raise TypeError("target_level must be a TargetLevel")
        if not isinstance(self.kind, AbiBackendCapabilityKind):
            raise TypeError("kind must be an AbiBackendCapabilityKind")
        if self.scope is not None and not isinstance(self.scope, AbiScope):
            raise TypeError("scope must be an AbiScope or None")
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


# Preserve the qualified names used by existing pickles while the facade
# continues to re-export these public types.
_PUBLIC_MODULE = "tools.universe_os_gap_analysis.evaluators.abi_backend"
for _public_type in (AbiScope, AbiBackendCapabilityKind, AbiBackendChecklistItem):
    bind_public_type(_public_type, _PUBLIC_MODULE)


__all__ = ["AbiBackendCapabilityKind", "AbiBackendChecklistItem", "AbiScope"]
