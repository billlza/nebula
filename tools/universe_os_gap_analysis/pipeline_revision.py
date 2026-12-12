"""Final repository-identity barrier for assessment publication."""

from __future__ import annotations

from .models import AssessmentRevision
from .revision import RevisionBindingError


# ``assessed_at_utc`` is intentionally absent: two coherent bindings taken at
# different times describe the same source when every field below is equal.
# ``evidence_axes`` is derived from commit/branch/describe/tags/cleanliness by
# AssessmentRevision and therefore is not a second, independent identity input.
SOURCE_IDENTITY_FIELDS: tuple[str, ...] = (
    "commit_id",
    "branch",
    "version",
    "describe",
    "tags",
    "repository_root_id",
    "worktree_clean",
    "fingerprint_algorithm",
    "worktree_fingerprint",
    "tracked_diff_hash",
    "untracked_path_set_hash",
    "excluded_paths",
)


def require_same_source_identity(
    expected: AssessmentRevision,
    rebound: AssessmentRevision,
) -> None:
    """Raise a structured drift error when two source bindings differ.

    This comparison is deliberately explicit so adding presentation metadata to
    ``AssessmentRevision`` cannot silently widen or weaken the publication
    boundary. The caller performs the second bind as close as possible to the
    output-directory swap.
    """

    if not isinstance(expected, AssessmentRevision):
        raise TypeError("expected must be an AssessmentRevision")
    if not isinstance(rebound, AssessmentRevision):
        raise RevisionBindingError(
            "REV-SNAPSHOT-INVALID",
            "final revision binder returned an invalid snapshot",
            operation="pre-commit-revision-check",
        )

    changed = tuple(
        field
        for field in SOURCE_IDENTITY_FIELDS
        if getattr(expected, field) != getattr(rebound, field)
    )
    if changed:
        raise RevisionBindingError(
            "REV-DRIFT",
            "repository source identity changed before publication: "
            + ", ".join(changed),
            operation="pre-commit-revision-check",
        )


__all__ = ["SOURCE_IDENTITY_FIELDS", "require_same_source_identity"]
