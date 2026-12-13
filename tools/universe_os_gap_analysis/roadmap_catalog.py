"""Canonical Universe OS roadmap workstream catalog."""

from __future__ import annotations

from .identifiers import reference
from .roadmap_types import RoadmapLane, RoadmapWorkstream

_WS_LANGUAGE = reference("pre-kernel-language-soundness")
_WS_SYSTEM_ABI = reference("pre-kernel-freestanding-system-abi")
_WS_BACKEND = reference("pre-kernel-independent-backend-bootstrap")
_WS_RUNTIME = reference("pre-kernel-freestanding-core-runtime")
_WS_BOOT_TOOLCHAIN = reference("pre-kernel-complete-boot-toolchain")
_WS_PRIMITIVE_OBJECT = reference("pre-kernel-primitive-et-rel-object")
_WS_LINKED_ELF = reference("pre-kernel-deterministic-linked-elf")
_WS_BOOT_MEDIA = reference("pre-kernel-boot-media")
_WS_QEMU_PROOF = reference("pre-kernel-qemu-serial-proof")

_WS_MEMORY = reference("post-boot-memory-management-mmu")
_WS_INTERRUPTS = reference("post-boot-interrupts")
_WS_SCHEDULER_SYSCALL = reference("post-boot-scheduler-syscall-capability")
_WS_DRIVERS = reference("post-boot-drivers-dma")
_WS_ISOLATION_USERSPACE = reference("post-boot-process-isolation-userspace")
_WS_STORAGE_NETWORK = reference("post-boot-storage-networking")
_WS_UPDATE_RECOVERY_SHELL = reference("post-boot-update-recovery-product-shell")

_BRANCH_BACKEND_RUNTIME = "backend-and-runtime"
_BRANCH_BOOT_TOOLCHAIN = "boot-toolchain"
_BRANCH_PRIMITIVE_OBJECT = "primitive-object"
_BRANCH_MEMORY = "memory-and-mmu"
_BRANCH_INTERRUPTS = "interrupts"
_BRANCH_DRIVERS = "drivers-and-storage"
_BRANCH_USERSPACE = "isolation-and-userspace"

_UNIMPLEMENTED = (
    "No direct implementation evidence for this capability exists at the bound "
    "revision, so its maturity is 0; plans and adjacent hosted assets grant no "
    "credit."
)


CANONICAL_WORKSTREAMS: tuple[RoadmapWorkstream, ...] = (
    RoadmapWorkstream(
        id=_WS_LANGUAGE,
        title="Low-level language soundness",
        lane=RoadmapLane.PRE_KERNEL,
        observed_fact=(
            "Language and tooling are a hosted foundation whose strongest "
            "repository-local capabilities sit at maturity 2; freestanding-grade "
            "soundness is not yet demonstrated."
        ),
        recommendation=(
            "Establish low-level language soundness (memory/type/ABI-relevant "
            "guarantees) as the first pre-kernel gate before any substrate work."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_SYSTEM_ABI,
        title="Freestanding system ABI",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_LANGUAGE,),
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Define and verify a freestanding system ABI once language soundness "
            "holds; it gates both the independent backend and the boot toolchain."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_BACKEND,
        title="Independent backend / bootstrap",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_SYSTEM_ABI,),
        parallel_group=_BRANCH_BACKEND_RUNTIME,
        observed_fact=(
            "Production compilation still depends on generated C++ and external "
            "host tooling, so an independent backend/bootstrap is unachieved and "
            "T1 remains blocked."
        ),
        recommendation=(
            "Build an independent backend/bootstrap path; this branch runs in "
            "parallel with the boot-toolchain branch after the system ABI gate."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_RUNTIME,
        title="Freestanding core / runtime",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_BACKEND,),
        parallel_group=_BRANCH_BACKEND_RUNTIME,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Deliver a freestanding core/runtime on top of the independent "
            "backend; it feeds the deterministic linked ELF join gate."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_BOOT_TOOLCHAIN,
        title="Complete boot toolchain",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_SYSTEM_ABI,),
        parallel_group=_BRANCH_BOOT_TOOLCHAIN,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Close the boot toolchain (target spec, linker script/input, "
            "relocation, startup object); this branch progresses independently of "
            "the backend/runtime branch and feeds the linked ELF join gate."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_PRIMITIVE_OBJECT,
        title="Primitive ET_REL object gate",
        lane=RoadmapLane.PRE_KERNEL,
        parallel_group=_BRANCH_PRIMITIVE_OBJECT,
        observed_fact=(
            "Primitive ET_REL relocatable-object emission is a clang-backed, "
            "narrowly scoped gate; it proves only its named scope and does not "
            "imply any later boot stage."
        ),
        recommendation=(
            "Keep the primitive ET_REL object gate as an independent input that "
            "joins the deterministic linked ELF, never as proof of later stages."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_LINKED_ELF,
        title="Deterministic linked ELF",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_RUNTIME, _WS_BOOT_TOOLCHAIN, _WS_PRIMITIVE_OBJECT),
        is_join=True,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Produce a deterministic linked ELF: the explicit join gate where the "
            "backend/runtime, boot-toolchain, and primitive-object branches "
            "converge before boot media."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_BOOT_MEDIA,
        title="Boot media",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_LINKED_ELF,),
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Assemble bootable media from the deterministic linked ELF before any "
            "execution proof."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_QEMU_PROOF,
        title="QEMU serial execution proof",
        lane=RoadmapLane.PRE_KERNEL,
        depends_on=(_WS_BOOT_MEDIA,),
        observed_fact=(
            "No QEMU serial execution proof exists yet; when one is added it "
            "proves only that the image boots and does not imply drivers, "
            "interrupts, MMU, scheduling, syscalls, isolation, storage, "
            "networking, userspace, or operations."
        ),
        recommendation=(
            "Demonstrate a QEMU serial execution proof as the final pre-kernel "
            "gate; the post-boot lane starts only after this proof."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_MEMORY,
        title="Memory management / MMU",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_QEMU_PROOF,),
        parallel_group=_BRANCH_MEMORY,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Gate memory management and the MMU separately after the boot proof; "
            "this branch runs in parallel with interrupts."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_INTERRUPTS,
        title="Interrupts",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_QEMU_PROOF,),
        parallel_group=_BRANCH_INTERRUPTS,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Gate interrupt handling separately after the boot proof; this branch "
            "runs in parallel with memory management and joins the scheduler gate."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_SCHEDULER_SYSCALL,
        title="Scheduler with syscall/capability",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_MEMORY, _WS_INTERRUPTS),
        is_join=True,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Deliver scheduling with the syscall/capability boundary as the "
            "explicit join gate where the memory and interrupt branches converge."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_DRIVERS,
        title="Drivers / DMA",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_SCHEDULER_SYSCALL,),
        parallel_group=_BRANCH_DRIVERS,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Gate drivers and DMA safety after the scheduler/syscall join; this "
            "branch runs in parallel with process isolation and userspace."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_ISOLATION_USERSPACE,
        title="Process isolation and userspace",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_SCHEDULER_SYSCALL,),
        parallel_group=_BRANCH_USERSPACE,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Gate process isolation and userspace after the scheduler/syscall "
            "join; this branch runs in parallel with drivers and joins operations."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_STORAGE_NETWORK,
        title="Storage and networking",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_DRIVERS,),
        parallel_group=_BRANCH_DRIVERS,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Gate storage and networking on top of drivers/DMA; it feeds the "
            "update/recovery/product-shell join gate."
        ),
    ),
    RoadmapWorkstream(
        id=_WS_UPDATE_RECOVERY_SHELL,
        title="Update/recovery and product shell",
        lane=RoadmapLane.POST_BOOT,
        depends_on=(_WS_STORAGE_NETWORK, _WS_ISOLATION_USERSPACE),
        is_join=True,
        observed_fact=_UNIMPLEMENTED,
        recommendation=(
            "Deliver update/recovery and the product shell as the explicit join "
            "gate where the storage/networking and isolation/userspace branches "
            "converge; this closes the post-boot lane."
        ),
    ),
)


__all__ = ["CANONICAL_WORKSTREAMS"]
