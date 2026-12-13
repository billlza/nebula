"""Requirement 10.1 hardware and firmware subsystem catalog."""

from __future__ import annotations

from ..identifiers import StableId
from .kernel_hardware_driver_types import (
    _DOC_KERNEL_BOUNDARY,
    CapabilityAspect,
    SubsystemChecklistItem,
)

_HARDWARE_ITEMS: tuple[SubsystemChecklistItem, ...] = (
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-target-firmware"),
        name="Target discovery and firmware",
        aspect=CapabilityAspect.HARDWARE,
        markers=("target discovery", "firmware", "uefi", "acpi", "device tree", "platform init"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence for target discovery and firmware "
             "handoff parsing (boot memory map, platform tables) in a freestanding "
             "artifact, not a boundary document."),
        ),
        non_claims=(
            ("No target-discovery or firmware-handoff implementation exists; the "
             "boundary document only describes future responsibilities."),
        ),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-boot-protocol"),
        name="Boot protocol",
        aspect=CapabilityAspect.HARDWARE,
        markers=("boot protocol", "limine", "multiboot", "boot handoff", "entry protocol"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence that a pinned boot protocol/ABI is "
             "honored by a linked, bootable kernel artifact."),
        ),
        non_claims=(
            ("A boot protocol/ABI candidate is documented but no implementation "
             "honors it; UOS-BOOT-001 remains planned."),
        ),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=1,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-early-console"),
        name="Early console",
        aspect=CapabilityAspect.HARDWARE,
        markers=("early console", "serial console", "uart", "debug console", "serial output"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of an early console (e.g. serial/UART) "
             "driven by kernel code, proven by execution."),
        ),
        non_claims=("No early console implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=2,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-timers"),
        name="Timers",
        aspect=CapabilityAspect.HARDWARE,
        markers=("timer", "clock source", "tick", "hpet", "apic timer", "monotonic clock"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a hardware timer/clock-source driver "
             "usable for scheduling and timekeeping."),
        ),
        non_claims=("No timer or clock-source implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=2,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-interrupts"),
        name="Interrupts",
        aspect=CapabilityAspect.HARDWARE,
        markers=("interrupt controller", "interrupt", "idt", "gic", "apic", "irq"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of interrupt-controller programming and "
             "an interrupt entry/dispatch path."),
        ),
        non_claims=("No interrupt model or interrupt-controller implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-traps"),
        name="Traps and exceptions",
        aspect=CapabilityAspect.HARDWARE,
        markers=("trap", "exception vector", "fault handler", "cpu exception", "synchronous exception"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a trap/exception vector table with "
             "fault handlers and defined return contracts."),
        ),
        non_claims=("No trap/exception handling implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-cpu-state"),
        name="CPU state management",
        aspect=CapabilityAspect.HARDWARE,
        markers=("cpu state", "register state", "privilege level", "cpu mode", "control register"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of CPU state and privilege-level "
             "management (control registers, mode transitions)."),
        ),
        non_claims=("No CPU-state or privilege-level management implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=2,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-mmu"),
        name="MMU",
        aspect=CapabilityAspect.HARDWARE,
        markers=("mmu", "memory management unit", "address translation", "tlb"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of MMU configuration and address "
             "translation control."),
        ),
        non_claims=("No MMU implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=2,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-page-tables"),
        name="Page tables",
        aspect=CapabilityAspect.HARDWARE,
        markers=("page table", "paging", "page mapping", "page directory", "pte"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of page-table construction and mapping "
             "management."),
        ),
        non_claims=("No page-table implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-physical-memory"),
        name="Physical memory management",
        aspect=CapabilityAspect.HARDWARE,
        markers=("physical memory", "frame allocator", "physical frame", "memory map", "phys mem"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a physical frame allocator over a "
             "parsed boot memory map."),
        ),
        non_claims=("No physical memory manager or frame allocator implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-virtual-memory"),
        name="Virtual memory management",
        aspect=CapabilityAspect.HARDWARE,
        markers=("virtual memory", "virtual address space", "vm mapping", "address space", "virt mem"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of a virtual memory manager governing "
             "address-space mappings."),
        ),
        non_claims=("No virtual memory manager implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=3,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=2,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-dma"),
        name="DMA",
        aspect=CapabilityAspect.HARDWARE,
        markers=("dma", "direct memory access", "dma buffer", "dma engine"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of DMA programming and DMA-safe memory "
             "policy."),
        ),
        non_claims=("No DMA implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=2,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-iommu"),
        name="IOMMU",
        aspect=CapabilityAspect.HARDWARE,
        markers=("iommu", "io mmu", "device address translation", "smmu"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            ("Direct implementation evidence of IOMMU configuration for device "
             "address isolation."),
        ),
        non_claims=("No IOMMU implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=2,
        safety_impact=2,
        claim_risk=1,
        target_unblock_value=1,
    ),
    SubsystemChecklistItem(
        capability_id=StableId("capability-hw-power-management"),
        name="Power management",
        aspect=CapabilityAspect.HARDWARE,
        markers=("power management", "power state", "cpu idle", "sleep state", "acpi power"),
        authoritative_paths=(_DOC_KERNEL_BOUNDARY,),
        requirement_refs=("10.1", "10.6"),
        acceptance_evidence=(
            "Direct implementation evidence of power-state and CPU idle management.",
        ),
        non_claims=("No power-management implementation exists.",),
        owner_area="Kernel & Hardware",
        dependency_criticality=1,
        safety_impact=1,
        claim_risk=1,
        target_unblock_value=1,
    ),
)
