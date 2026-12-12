"""Declarative Requirement 8 catalog for runtime, library, and packages."""

from __future__ import annotations

from ..identifiers import StableId
from ..models import GapCategory, TargetLevel
from .runtime_library_package_types import (
    CapabilityKind,
    LibraryLayer,
    PackageFacet,
    RuntimeAspect,
    RuntimeLibraryChecklistItem,
    _LAYER_CAPABILITY_IDS,
)


_PARENT_T1 = StableId("capability-t1-language-platform")
_PARENT_T2 = StableId("capability-t2-freestanding-substrate")

# Matching is deterministic substring detection over normalized claim text.
_FREESTANDING_MARKERS: tuple[str, ...] = (
    "freestanding",
    "free-standing",
    "no-std",
    "no_std",
    "nostd",
    "bare-metal",
    "bare metal",
)

_HOSTED_MARKERS: tuple[str, ...] = (
    "hosted",
    "host os",
    "host operating system",
    "c++ standard library",
    "libc++",
    "libstdc++",
    "runtime header",
)

_VERIFICATION_MARKERS: tuple[str, ...] = (
    "stability policy",
    "compatibility policy",
    "cross-platform",
    "cross platform",
    "verified",
    "verification",
    "conformance",
)


def _runtime_item(
    aspect: RuntimeAspect,
    capability_slug: str,
    name: str,
    kind: CapabilityKind,
    target_level: TargetLevel,
    parent: StableId,
    markers: tuple[str, ...],
    acceptance: str,
    non_claim: str,
) -> RuntimeLibraryChecklistItem:
    return RuntimeLibraryChecklistItem(
        capability_id=StableId(f"capability-runtime-{capability_slug}"),
        name=name,
        target_level=target_level,
        parent_capability_id=parent,
        kind=kind,
        markers=markers,
        authoritative_paths=(
            "docs/universeos/no_std_runtime.md",
            "spec/library_layers.md",
            "runtime/nebula_runtime.hpp",
        ),
        unsatisfied_category=(
            GapCategory.IMPLEMENTATION
            if kind is not CapabilityKind.HOSTED_PRESENT
            else GapCategory.IMPLEMENTATION
        ),
        requirement_refs=("8.1",),
        acceptance_evidence=(acceptance,),
        non_claims=(non_claim,),
        owner_area="Freestanding Runtime",
    )


_RUNTIME_ITEMS: tuple[RuntimeLibraryChecklistItem, ...] = (
    _runtime_item(
        RuntimeAspect.HOSTED_RUNTIME_SERVICES,
        "hosted-services",
        "Hosted runtime services",
        CapabilityKind.HOSTED_PRESENT,
        TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        _PARENT_T1,
        ("hosted runtime", "runtime service", "runtime header", "host runtime"),
        "Current hosted runtime services implemented on the host OS and C++ runtime.",
        "Hosted runtime services depend on the host OS and are not a freestanding runtime.",
    ),
    _runtime_item(
        RuntimeAspect.FREESTANDING_STARTUP,
        "freestanding-startup",
        "Freestanding startup sequence",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("startup", "start-up", "crt0", "_start", "entry point"),
        "A freestanding startup sequence that runs without a hosted runtime.",
        "There is no freestanding startup runtime; the CLI no-std rejection and the "
        "primitive object path are not a runtime.",
    ),
    _runtime_item(
        RuntimeAspect.STATIC_INITIALIZATION,
        "static-init",
        "Freestanding static initialization",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("static init", "static initialization", "global constructor", "ctors", "init array"),
        "A freestanding static-initialization order and mechanism with implementation evidence.",
        "Freestanding static initialization is unspecified and unimplemented.",
    ),
    _runtime_item(
        RuntimeAspect.PANIC_BEHAVIOR,
        "panic",
        "Freestanding panic behavior",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("panic", "abort handler", "panic handler"),
        "A freestanding panic policy and handler with implementation evidence.",
        "Freestanding panic behavior is unspecified and unimplemented.",
    ),
    _runtime_item(
        RuntimeAspect.ALLOCATION_HOOKS,
        "allocation-hooks",
        "Freestanding allocation hooks",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("allocation hook", "allocator hook", "global allocator", "alloc hook", "allocation policy"),
        "Freestanding allocation hooks and an allocator-failure policy with implementation evidence.",
        "Freestanding allocation hooks are unspecified and unimplemented.",
    ),
    _runtime_item(
        RuntimeAspect.TERMINATION,
        "termination",
        "Freestanding termination",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("termination", "atexit", "exit handler", "process exit", "shutdown sequence"),
        "A freestanding termination path with implementation evidence.",
        "Freestanding termination is unspecified and unimplemented.",
    ),
    _runtime_item(
        RuntimeAspect.UNWINDING,
        "unwinding",
        "Freestanding unwinding",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("unwind", "unwinding", "stack unwinding", "landing pad"),
        "A freestanding stack-unwinding mechanism with implementation evidence.",
        "Freestanding unwinding is unspecified and unimplemented.",
    ),
    _runtime_item(
        RuntimeAspect.EXCEPTION_POLICY,
        "exception-policy",
        "Freestanding exception policy",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("exception policy", "exception handling", "throw", "exception model"),
        "A freestanding exception policy with implementation evidence.",
        "Freestanding exception policy is unspecified and unimplemented.",
    ),
    _runtime_item(
        RuntimeAspect.RUNTIME_ABI,
        "runtime-abi",
        "Freestanding runtime ABI",
        CapabilityKind.FREESTANDING_IMPL,
        TargetLevel.T2_FREESTANDING_SUBSTRATE,
        _PARENT_T2,
        ("runtime abi", "runtime interface abi", "freestanding abi"),
        "A freestanding runtime ABI contract with implementation evidence.",
        "A freestanding runtime ABI is unspecified and unimplemented.",
    ),
)

_STD_ITEM = RuntimeLibraryChecklistItem(
    capability_id=StableId("capability-std-library-assessment"),
    name="Current std library assessment",
    target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
    parent_capability_id=_PARENT_T1,
    kind=CapabilityKind.ASSESSMENT,
    markers=("std module", "standard library", "std::", "bundled std", "std library"),
    authoritative_paths=("spec/library_layers.md", "std/"),
    unsatisfied_category=GapCategory.VERIFICATION,
    requirement_refs=("8.2",),
    acceptance_evidence=(
        "A std assessment covering API coverage, host dependency, allocation "
        "behavior, platform coverage, stability, and verification, with a "
        "compatibility/stability policy and cross-platform verification evidence.",
    ),
    non_claims=(
        "The current std is hosted: it depends on the host OS and C++ standard "
        "library and is not verified as a freestanding, cross-platform stable API.",
    ),
    owner_area="Standard Library",
)

_LAYER_ITEMS: tuple[RuntimeLibraryChecklistItem, ...] = (
    RuntimeLibraryChecklistItem(
        capability_id=_LAYER_CAPABILITY_IDS[LibraryLayer.FUTURE_CORE],
        name="Future core library layer",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        parent_capability_id=_PARENT_T2,
        kind=CapabilityKind.FUTURE_LAYER,
        markers=("core::", "future core", "core layer", "freestanding core", "`core`"),
        authoritative_paths=("spec/library_layers.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("8.3", "8.4"),
        acceptance_evidence=(
            "A freestanding core library with resolver and implementation support "
            "and direct implementation evidence.",
        ),
        non_claims=(
            "The future core layer is planned; core:: imports without resolver and "
            "implementation support are Planned.",
        ),
        owner_area="Freestanding Runtime",
    ),
    RuntimeLibraryChecklistItem(
        capability_id=_LAYER_CAPABILITY_IDS[LibraryLayer.HOSTED_STD],
        name="Hosted std library layer",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        parent_capability_id=_PARENT_T1,
        kind=CapabilityKind.HOSTED_PRESENT,
        markers=("hosted std", "std layer", "bundled std", "hosted standard library"),
        authoritative_paths=("spec/library_layers.md", "std/"),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("8.3",),
        acceptance_evidence=(
            "A current hosted std layer implemented on the host OS with direct "
            "implementation evidence.",
        ),
        non_claims=(
            "The hosted std layer is a separate domain from future core and future "
            "system and cannot promote freestanding maturity.",
        ),
        owner_area="Standard Library",
    ),
    RuntimeLibraryChecklistItem(
        capability_id=_LAYER_CAPABILITY_IDS[LibraryLayer.FUTURE_SYSTEM],
        name="Future system library layer",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        parent_capability_id=_PARENT_T2,
        kind=CapabilityKind.FUTURE_LAYER,
        markers=("system::", "future system", "system layer", "`system`"),
        authoritative_paths=("spec/library_layers.md",),
        unsatisfied_category=GapCategory.IMPLEMENTATION,
        requirement_refs=("8.3", "8.4"),
        acceptance_evidence=(
            "A freestanding system library with resolver and implementation support "
            "and direct implementation evidence.",
        ),
        non_claims=(
            "The future system layer is planned; system:: imports without resolver "
            "and implementation support are Planned.",
        ),
        owner_area="Freestanding Runtime",
    ),
)


def _package_item(
    facet: PackageFacet,
    slug: str,
    name: str,
    markers: tuple[str, ...],
    unsatisfied_category: GapCategory,
) -> RuntimeLibraryChecklistItem:
    return RuntimeLibraryChecklistItem(
        capability_id=StableId(f"capability-package-{slug}"),
        name=name,
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        parent_capability_id=_PARENT_T1,
        kind=CapabilityKind.PACKAGE_FACET,
        markers=markers,
        authoritative_paths=(
            "docs/official_package_tiering.md",
            "spec/library_layers.md",
        ),
        unsatisfied_category=unsatisfied_category,
        requirement_refs=("8.5",),
        acceptance_evidence=(
            f"Implemented {name.lower()} support with direct implementation evidence.",
        ),
        non_claims=(f"{name} has no accepted implementation evidence.",),
        owner_area="Package & Ecosystem",
    )


_PACKAGE_ITEMS: tuple[RuntimeLibraryChecklistItem, ...] = (
    _package_item(
        PackageFacet.MANIFEST, "manifest", "Package manifest",
        ("manifest", "nebula.toml", "package manifest"), GapCategory.IMPLEMENTATION,
    ),
    _package_item(
        PackageFacet.WORKSPACE, "workspace", "Workspace support",
        ("workspace",), GapCategory.IMPLEMENTATION,
    ),
    _package_item(
        PackageFacet.LOCK, "lock", "Lock file",
        ("lockfile", "lock file", "nebula.lock", "lock:"), GapCategory.IMPLEMENTATION,
    ),
    _package_item(
        PackageFacet.LOCAL_REGISTRY, "local-registry", "Local registry",
        ("local registry", "offline registry", "vendored registry"), GapCategory.ECOSYSTEM,
    ),
    _package_item(
        PackageFacet.HOSTED_REGISTRY, "hosted-registry", "Hosted registry helpers",
        ("hosted registry", "remote registry", "registry helper"), GapCategory.ECOSYSTEM,
    ),
    _package_item(
        PackageFacet.GIT_DEPENDENCY, "git-dependency", "Git dependencies",
        ("git dependency", "git dependencies", "git+", "git source"),
        GapCategory.IMPLEMENTATION,
    ),
    _package_item(
        PackageFacet.NATIVE_DEPENDENCY, "native-dependency", "Native dependencies",
        ("native dependency", "native dependencies", "system library dependency", "native library"),
        GapCategory.IMPLEMENTATION,
    ),
    _package_item(
        PackageFacet.REPRODUCIBILITY, "reproducibility", "Reproducible builds",
        ("reproducib", "deterministic build", "reproducible build"),
        GapCategory.VERIFICATION,
    ),
    _package_item(
        PackageFacet.SIGNING, "signing", "Package signing",
        ("signing", "signature", "signed package", "provenance signature"),
        GapCategory.ECOSYSTEM,
    ),
    _package_item(
        PackageFacet.VULNERABILITY_RESPONSE, "vulnerability-response", "Vulnerability response",
        ("vulnerability", "advisory", "security response", "cve"), GapCategory.ECOSYSTEM,
    ),
    _package_item(
        PackageFacet.COMPATIBILITY, "compatibility", "Package compatibility governance",
        ("package compatibility", "semver", "version compatibility", "compatibility governance"),
        GapCategory.ECOSYSTEM,
    ),
    _package_item(
        PackageFacet.OFFLINE_OPERATION, "offline", "Offline operation",
        ("offline operation", "offline mode", "offline install", "air-gapped", "air gapped"),
        GapCategory.ECOSYSTEM,
    ),
)


RUNTIME_LIBRARY_PACKAGE_CHECKLIST: tuple[RuntimeLibraryChecklistItem, ...] = (
    *_RUNTIME_ITEMS,
    _STD_ITEM,
    *_LAYER_ITEMS,
    *_PACKAGE_ITEMS,
)


__all__ = ["RUNTIME_LIBRARY_PACKAGE_CHECKLIST"]
