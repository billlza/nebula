"""Declarative specification of the pre-kernel boot candidate chain.

The catalog deliberately contains data only.  Validation and evaluation are
separate layers, preventing either concern from becoming an alternate source
of boot-stage semantics.
"""

from __future__ import annotations

from ..identifiers import StableId
from ..models import TargetLevel
from .boot_types import BootGateSpec, BootStageKind

# Parent T-level umbrella capabilities from ``catalog.CAPABILITY_DEFINITIONS``.
_PARENT_T2 = StableId("capability-t2-freestanding-substrate")
_PARENT_T3 = StableId("capability-t3-kernel-foundation")

# Parallel-branch labels for the two independent pre-join workstreams.
BRANCH_BACKEND_BOOTSTRAP = "backend-bootstrap"
BRANCH_BOOT_TOOLCHAIN = "boot-toolchain"

# The join gate key where both branches and the primitive object input converge.
JOIN_GATE_KEY = "deterministic-linked-elf"


BOOT_CHAIN_SPECS: tuple[BootGateSpec, ...] = (
    # Upstream candidates are chain scaffolding owned by other evaluators.
    BootGateSpec(
        key="low-level-soundness",
        title="Low-level language soundness",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        kind=BootStageKind.UPSTREAM_CANDIDATE,
        dependency_keys=(),
        requirement_refs=("12.5", "15.7"),
        acceptance_evidence=(
            ("Normative low-level language semantics (layout, initialization, "
             "destruction, aliasing, system-call boundaries) with direct evidence."),
        ),
        non_claims=(
            ("This candidate is owned by the language/safety evaluators; the boot "
             "evaluator only positions it as the chain root."),
        ),
        owner_area="Language & Safety",
    ),
    BootGateSpec(
        key="system-abi",
        title="Freestanding system ABI",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.UPSTREAM_CANDIDATE,
        dependency_keys=("low-level-soundness",),
        requirement_refs=("12.5", "15.7"),
        acceptance_evidence=(
            ("A freestanding system ABI (calling convention, symbol, layout, and "
             "alignment rules) independent of the hosted runtime."),
        ),
        non_claims=(
            ("This candidate is owned by the ABI/backend evaluator; the boot chain "
             "consumes it as the common predecessor of both parallel branches."),
        ),
        owner_area="ABI & Backend",
    ),
    BootGateSpec(
        key="independent-backend-bootstrap",
        title="Independent backend / bootstrap",
        target_level=TargetLevel.T1_INDEPENDENT_LANGUAGE_PLATFORM,
        kind=BootStageKind.UPSTREAM_CANDIDATE,
        dependency_keys=("system-abi",),
        requirement_refs=("12.5", "12.7", "15.7"),
        acceptance_evidence=(
            ("An accepted independent backend/bootstrap path with no generated-C++ "
             "or external host-toolchain production dependency."),
        ),
        non_claims=(
            ("Owned by the ABI/backend evaluator; positioned here as the head of the "
             "backend/bootstrap parallel branch."),
        ),
        owner_area="ABI & Backend",
        parallel_branch=BRANCH_BACKEND_BOOTSTRAP,
    ),
    BootGateSpec(
        key="freestanding-runtime",
        title="Freestanding core / runtime",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.UPSTREAM_CANDIDATE,
        dependency_keys=("independent-backend-bootstrap",),
        requirement_refs=("12.5", "12.7", "15.7"),
        acceptance_evidence=(
            ("A freestanding core/runtime (startup, static init, panic, allocation, "
             "termination) with no hosted-runtime dependency."),
        ),
        non_claims=(
            ("Owned by the freestanding-runtime evaluator; positioned here as the "
             "backend/bootstrap-branch predecessor of the linked-ELF join."),
        ),
        owner_area="Freestanding Runtime",
        parallel_branch=BRANCH_BACKEND_BOOTSTRAP,
    ),
    BootGateSpec(
        key="primitive-et-rel-object",
        title="Primitive ET_REL relocatable-object proof",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.UPSTREAM_CANDIDATE,
        dependency_keys=(),
        requirement_refs=("7.7", "15.7"),
        acceptance_evidence=(
            ("Clang-backed ELF64 relocatable-object (ET_REL) emission for the "
             "primitive freestanding type subset."),
        ),
        non_claims=(
            ("A primitive ET_REL relocatable-object proof is only an input to the "
             "deterministic-linked-ELF join; it does not satisfy deterministic "
             "linking, boot media, or boot execution, nor does it prove a direct "
             "backend, linked image, runtime, or boot capability."),
        ),
        owner_area="ABI & Backend",
        markers=(
            "et_rel",
            "relocatable object",
            "relocatable-object",
            "primitive freestanding",
            "primitive object",
            "freestanding object",
        ),
        is_primitive_object=True,
    ),
    # Closed boot-toolchain branch: six independently evidenced stages.
    BootGateSpec(
        key="target-spec",
        title="Boot target specification",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("system-abi",),
        requirement_refs=("7.7", "10.1", "12.5"),
        acceptance_evidence=(
            ("A reproducible target specification (architecture, data layout, and "
             "code model) with direct implementation evidence."),
        ),
        non_claims=(
            ("No reproducible boot target specification is implemented; a documented "
             "target description is not target-specification evidence."),
        ),
        owner_area="Boot Toolchain",
        markers=(
            "target specification",
            "target spec",
            "target triple",
            "target model",
            "target descriptor",
        ),
        parent_capability_id=_PARENT_T2,
        parallel_branch=BRANCH_BOOT_TOOLCHAIN,
    ),
    BootGateSpec(
        key="boot-protocol",
        title="Boot protocol and firmware handoff",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("system-abi",),
        requirement_refs=("7.7", "10.1", "12.5"),
        acceptance_evidence=(
            ("An implemented boot protocol / firmware handoff contract (entry state, "
             "memory map, and hand-off registers) for a supported target."),
        ),
        non_claims=(
            ("No boot protocol or firmware handoff is implemented; this remains an "
             "explicit non-claim."),
        ),
        owner_area="Boot Toolchain",
        markers=(
            "boot protocol",
            "multiboot",
            "uefi",
            "bios boot",
            "bootloader handoff",
            "firmware handoff",
        ),
        parent_capability_id=_PARENT_T2,
        parallel_branch=BRANCH_BOOT_TOOLCHAIN,
    ),
    BootGateSpec(
        key="boot-entry",
        title="Boot entry point",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("system-abi",),
        requirement_refs=("7.7", "10.1", "12.5"),
        acceptance_evidence=(
            ("An implemented freestanding entry point that establishes an initial "
             "execution environment before runtime startup."),
        ),
        non_claims=(
            ("No freestanding boot entry point is implemented; this remains an "
             "explicit non-claim."),
        ),
        owner_area="Boot Toolchain",
        markers=(
            "boot entry",
            "entry point",
            "_start symbol",
            "kernel entry point",
            "reset vector",
        ),
        parent_capability_id=_PARENT_T2,
        parallel_branch=BRANCH_BOOT_TOOLCHAIN,
    ),
    BootGateSpec(
        key="linker-script-input",
        title="Linker script / linker inputs",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("system-abi",),
        requirement_refs=("7.7", "12.5"),
        acceptance_evidence=(
            ("Implemented linker scripts and linker inputs that place sections and "
             "symbols deterministically for a freestanding image."),
        ),
        non_claims=(
            ("No linker script or linker-input control is implemented; this remains "
             "an explicit non-claim."),
        ),
        owner_area="Boot Toolchain",
        markers=(
            "linker script",
            "linker input",
            "link script",
            "ld script",
            "linker.ld",
            "section placement",
        ),
        parent_capability_id=_PARENT_T2,
        parallel_branch=BRANCH_BOOT_TOOLCHAIN,
    ),
    BootGateSpec(
        key="relocation",
        title="Relocation support",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("system-abi",),
        requirement_refs=("7.7", "12.5"),
        acceptance_evidence=(
            ("Implemented relocation processing that resolves relocation entries "
             "during linking for a freestanding image."),
        ),
        non_claims=(
            ("No relocation processing is implemented; a primitive relocatable-object "
             "emission is not relocation-support evidence."),
        ),
        owner_area="Boot Toolchain",
        markers=(
            "relocation processing",
            "relocation support",
            "apply relocation",
            "resolve relocation",
            "relocation entries",
        ),
        parent_capability_id=_PARENT_T2,
        parallel_branch=BRANCH_BOOT_TOOLCHAIN,
    ),
    BootGateSpec(
        key="startup-object",
        title="Startup object",
        target_level=TargetLevel.T2_FREESTANDING_SUBSTRATE,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("system-abi",),
        requirement_refs=("7.7", "12.5"),
        acceptance_evidence=(
            ("An implemented startup object (crt-equivalent) that prepares the "
             "environment and transfers control to the freestanding entry point."),
        ),
        non_claims=(
            "No startup object is implemented; this remains an explicit non-claim.",
        ),
        owner_area="Boot Toolchain",
        markers=(
            "startup object",
            "crt0",
            "crt object",
            "startup code",
            "start object",
        ),
        parent_capability_id=_PARENT_T2,
        parallel_branch=BRANCH_BOOT_TOOLCHAIN,
    ),
    # Deterministic linked ELF is the explicit join gate.
    BootGateSpec(
        key=JOIN_GATE_KEY,
        title="Deterministic linked ELF",
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=(
            "freestanding-runtime",
            "primitive-et-rel-object",
            "target-spec",
            "boot-protocol",
            "boot-entry",
            "linker-script-input",
            "relocation",
            "startup-object",
        ),
        requirement_refs=("7.7", "12.5", "12.7", "15.7"),
        acceptance_evidence=(
            ("A deterministic, fully linked ELF image produced from the freestanding "
             "runtime and the complete boot toolchain, reproducible across builds."),
        ),
        non_claims=(
            ("No deterministic linked ELF image exists; a primitive ET_REL "
             "relocatable-object proof does not satisfy this join gate."),
        ),
        owner_area="Boot Chain",
        markers=(
            "linked elf",
            "linked image",
            "deterministic link",
            "linked executable",
            "fully linked",
        ),
        parent_capability_id=_PARENT_T3,
        is_join_gate=True,
    ),
    BootGateSpec(
        key="boot-media",
        title="Boot media assembly",
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=(JOIN_GATE_KEY,),
        requirement_refs=("7.7", "10.1", "12.5", "15.7"),
        acceptance_evidence=(
            ("A bootable media artifact assembled from the deterministic linked ELF "
             "image (disk/ISO image) suitable for a supported target."),
        ),
        non_claims=(
            ("No boot media assembly exists; boot media requires a deterministic "
             "linked ELF and cannot be produced from a relocatable object alone."),
        ),
        owner_area="Boot Chain",
        markers=(
            "boot media",
            "disk image",
            "bootable image",
            "iso image",
            "boot disk",
            "media assembly",
        ),
        parent_capability_id=_PARENT_T3,
    ),
    BootGateSpec(
        key="qemu-execution",
        title="QEMU serial execution proof",
        target_level=TargetLevel.T3_BOOT_AND_KERNEL_FOUNDATION,
        kind=BootStageKind.BOOT_STAGE,
        dependency_keys=("boot-media",),
        requirement_refs=("7.7", "10.1", "12.5", "15.7"),
        acceptance_evidence=(
            ("A reproducible QEMU boot that executes the boot media and emits the "
             "expected serial output for a supported target."),
        ),
        non_claims=(
            ("No QEMU boot execution exists; a passing serial-hello would prove only "
             "boot execution and would not imply drivers, interrupts, MMU, "
             "scheduler, syscalls, isolation, storage, networking, or userspace."),
        ),
        owner_area="Boot Chain",
        markers=(
            "qemu",
            "serial hello",
            "serial output",
            "boot execution",
            "emulator boot",
        ),
        parent_capability_id=_PARENT_T3,
    ),
)


__all__ = [
    "BOOT_CHAIN_SPECS",
    "BRANCH_BACKEND_BOOTSTRAP",
    "BRANCH_BOOT_TOOLCHAIN",
    "JOIN_GATE_KEY",
]
