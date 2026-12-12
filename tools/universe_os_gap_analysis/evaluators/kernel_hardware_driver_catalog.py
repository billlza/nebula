"""Ordered kernel, hardware, and driver subsystem catalog."""

from __future__ import annotations

from .driver_hardware_catalog import _DRIVER_ITEMS
from .kernel_hardware_catalog import _HARDWARE_ITEMS
from .kernel_hardware_driver_types import SubsystemChecklistItem
from .kernel_subsystem_catalog import _KERNEL_ITEMS

KERNEL_HARDWARE_DRIVER_CHECKLIST: tuple[SubsystemChecklistItem, ...] = (
    _HARDWARE_ITEMS + _KERNEL_ITEMS + _DRIVER_ITEMS
)
