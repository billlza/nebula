"""Controlled process environment and host-platform summaries."""

from __future__ import annotations

import os
import platform

from .execution_models import EnvironmentSummary, PlatformSummary, sequence_digest


def controlled_environment() -> tuple[dict[str, str], EnvironmentSummary]:
    """Return the fixed minimal environment inherited by an allowlisted command."""

    environment = {
        "HOME": "",
        "LANG": "C",
        "LC_ALL": "C",
        "PATH": "",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "TZ": "UTC",
    }
    inherited: list[str] = []
    if os.name == "nt":
        for name in ("SystemRoot", "WINDIR"):
            value = os.environ.get(name)
            if value:
                environment[name] = value
                inherited.append(name)
    flattened = tuple(f"{key}={environment[key]}" for key in sorted(environment))
    return environment, EnvironmentSummary(
        variable_names=tuple(environment),
        inherited_variable_names=tuple(inherited),
        environment_digest=sequence_digest(flattened),
    )


def platform_summary() -> PlatformSummary:
    """Capture the stable non-secret platform fields bound into evidence."""

    return PlatformSummary(
        system=platform.system() or "Unknown",
        release=platform.release() or "Unknown",
        machine=platform.machine() or "Unknown",
        python_implementation=platform.python_implementation() or "Unknown",
    )


__all__ = ["controlled_environment", "platform_summary"]
