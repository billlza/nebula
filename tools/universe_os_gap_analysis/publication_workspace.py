"""Deterministic filesystem workspace identity for assessment publication."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def publication_workspace(output_dir: str | os.PathLike[str]) -> Path:
    """Return the exact internal workspace callers must exclude as output.

    The workspace is a deterministic sibling of the dedicated output root, is
    isolated per canonical output path, and stays on the same filesystem so
    generation renames cannot cross devices. Callers that fingerprint a source
    tree must exclude both the output root and this exact path.
    """

    destination = Path(output_dir).resolve(strict=False)
    if destination == destination.parent:
        raise ValueError("output directory must not be a filesystem root")
    key = hashlib.sha256(os.fsencode(destination)).hexdigest()[:24]
    # The digest creates a compact namespace; it is not an authenticity or
    # tamper-resistance mechanism.
    return destination.parent / f".assessment-publish-{key}"
