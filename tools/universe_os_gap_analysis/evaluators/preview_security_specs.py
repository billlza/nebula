"""Closed vocabulary and declarative catalog for preview-security obligations."""

from __future__ import annotations

from dataclasses import dataclass

from ..models import ClosedStrEnum
from ..public_api_compat import bind_public_type


class SecurityObligation(ClosedStrEnum):
    """The four Requirement 9.8 obligations a preview security subject accrues."""

    MAINTENANCE = "maintenance"
    CERTIFICATION = "certification"
    DEPLOYMENT = "deployment"
    VULNERABILITY_RESPONSE = "vulnerability-response"


class SubjectKind(ClosedStrEnum):
    """Whether a subject is an ecosystem/release capability or a responsibility."""

    CAPABILITY = "capability"
    RESPONSIBILITY = "responsibility"


@dataclass(frozen=True, slots=True)
class ObligationSpec:
    """A Requirement 9.8 obligation with detection markers and acceptance text."""

    obligation: SecurityObligation
    label: str
    markers: tuple[str, ...]
    acceptance_evidence: str

    def __post_init__(self) -> None:
        if not isinstance(self.obligation, SecurityObligation):
            raise TypeError("obligation must be a SecurityObligation")
        if not self.label.strip():
            raise ValueError("label must not be empty")
        markers = tuple(self.markers)
        if not markers:
            raise ValueError("markers must not be empty")
        object.__setattr__(self, "markers", markers)
        if not self.acceptance_evidence.strip():
            raise ValueError("acceptance_evidence must not be empty")


OBLIGATION_SPECS: tuple[ObligationSpec, ...] = (
    ObligationSpec(
        obligation=SecurityObligation.MAINTENANCE,
        label="maintenance",
        markers=(
            "security maintenance",
            "actively maintained",
            "maintenance process",
            "maintenance lifecycle",
            "maintained package",
            "ongoing maintenance",
        ),
        acceptance_evidence=(
            "Direct GA-tier evidence of a sustained security-maintenance process "
            "for the preview security-sensitive subject."
        ),
    ),
    ObligationSpec(
        obligation=SecurityObligation.CERTIFICATION,
        label="certification",
        markers=(
            "certification",
            "certified",
            "compliance certification",
            "security certification",
            "attested compliance",
        ),
        acceptance_evidence=(
            "Direct GA-tier evidence of security certification/compliance for the "
            "preview security-sensitive subject."
        ),
    ),
    ObligationSpec(
        obligation=SecurityObligation.DEPLOYMENT,
        label="deployment",
        markers=(
            "production deployment",
            "deployment process",
            "deployment pipeline",
            "supported deployment",
            "deployed in production",
        ),
        acceptance_evidence=(
            "Direct GA-tier evidence of a supported production deployment path for "
            "the preview security-sensitive subject."
        ),
    ),
    ObligationSpec(
        obligation=SecurityObligation.VULNERABILITY_RESPONSE,
        label="vulnerability response",
        markers=(
            "vulnerability response",
            "vulnerability-response",
            "cve response",
            "security advisory",
            "incident response",
            "coordinated disclosure",
        ),
        acceptance_evidence=(
            "Direct GA-tier evidence of a vulnerability-response/incident-response "
            "process for the preview security-sensitive subject."
        ),
    ),
)

# Preserve the established public facade identity for repr/pickle consumers.
_PUBLIC_MODULE = (
    "tools.universe_os_gap_analysis.evaluators.preview_security_obligations"
)
for _public_type in (SecurityObligation, SubjectKind, ObligationSpec):
    bind_public_type(_public_type, _PUBLIC_MODULE)
