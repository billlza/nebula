"""Repository revision and provenance models for gap analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .identifiers import RepositoryPath, StableId
from .model_enums import RevisionOrigin
from .model_normalization import (
    _bind_public_types,
    _require_text,
    _sorted_models,
    _strings,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class TagBinding:
    name: str
    peeled_commit: str

    def __post_init__(self) -> None:
        _require_text("name", self.name)
        _require_text("peeled_commit", self.peeled_commit)


@dataclass(frozen=True, slots=True, kw_only=True)
class TaggedReleaseAxis:
    describe: str
    tags: tuple[TagBinding, ...] = ()
    origin: RevisionOrigin = field(default=RevisionOrigin.TAGGED_RELEASE, init=False)

    def __post_init__(self) -> None:
        _require_text("describe", self.describe)
        tags = tuple(self.tags)
        if not all(isinstance(item, TagBinding) for item in tags):
            raise TypeError("tags must contain TagBinding values")
        normalized = tuple(sorted(tags, key=lambda item: item.name))
        if len({item.name for item in normalized}) != len(normalized):
            raise ValueError("tag names must be unique")
        object.__setattr__(self, "tags", normalized)


@dataclass(frozen=True, slots=True, kw_only=True)
class CommittedRevisionAxis:
    commit_id: str
    branch: str
    origin: RevisionOrigin = field(default=RevisionOrigin.COMMITTED_REVISION, init=False)

    def __post_init__(self) -> None:
        _require_text("commit_id", self.commit_id)
        _require_text("branch", self.branch)


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrentWorktreeAxis:
    base_commit_id: str
    worktree_clean: bool
    origin: RevisionOrigin = field(default=RevisionOrigin.CURRENT_WORKTREE, init=False)

    def __post_init__(self) -> None:
        _require_text("base_commit_id", self.base_commit_id)
        if not isinstance(self.worktree_clean, bool):
            raise TypeError("worktree_clean must be a bool")


@dataclass(frozen=True, slots=True, kw_only=True)
class RevisionEvidenceAxes:
    tagged_release: TaggedReleaseAxis
    committed_revision: CommittedRevisionAxis
    current_worktree: CurrentWorktreeAxis

    def __post_init__(self) -> None:
        if not isinstance(self.tagged_release, TaggedReleaseAxis):
            raise TypeError("tagged_release must be a TaggedReleaseAxis")
        if not isinstance(self.committed_revision, CommittedRevisionAxis):
            raise TypeError("committed_revision must be a CommittedRevisionAxis")
        if not isinstance(self.current_worktree, CurrentWorktreeAxis):
            raise TypeError("current_worktree must be a CurrentWorktreeAxis")


@dataclass(frozen=True, slots=True, kw_only=True)
class ExcludedPath:
    path: RepositoryPath
    reason: str
    rule_version: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "path", RepositoryPath(self.path))
        _require_text("reason", self.reason)
        _require_text("rule_version", self.rule_version)


@dataclass(frozen=True, slots=True, kw_only=True)
class AssessmentRevision:
    schema_version: str
    commit_id: str
    branch: str
    version: str
    describe: str
    tags: tuple[str, ...]
    worktree_clean: bool
    assessed_at_utc: datetime
    fingerprint_algorithm: str
    worktree_fingerprint: str
    tracked_diff_hash: str
    untracked_path_set_hash: str
    excluded_paths: tuple[ExcludedPath, ...]
    repository_root_id: StableId
    evidence_axes: RevisionEvidenceAxes | None = None

    def __post_init__(self) -> None:
        for name in (
            "schema_version", "commit_id", "branch", "version", "describe",
            "fingerprint_algorithm", "worktree_fingerprint", "tracked_diff_hash",
            "untracked_path_set_hash",
        ):
            _require_text(name, getattr(self, name))
        if not isinstance(self.worktree_clean, bool):
            raise TypeError("worktree_clean must be a bool")
        if not isinstance(self.assessed_at_utc, datetime):
            raise TypeError("assessed_at_utc must be a datetime")
        if self.assessed_at_utc.tzinfo is None or self.assessed_at_utc.utcoffset() is None:
            raise ValueError("assessed_at_utc must be timezone-aware")
        object.__setattr__(self, "repository_root_id", StableId(self.repository_root_id))
        object.__setattr__(self, "tags", _strings(self.tags))
        excluded_paths = tuple(self.excluded_paths)
        if not all(isinstance(item, ExcludedPath) for item in excluded_paths):
            raise TypeError("excluded_paths must contain ExcludedPath values")
        object.__setattr__(self, "excluded_paths", _sorted_models(excluded_paths, "path"))
        axes = self.evidence_axes
        if axes is None:
            axes = RevisionEvidenceAxes(
                tagged_release=TaggedReleaseAxis(
                    describe=self.describe,
                    tags=tuple(
                        TagBinding(name=tag, peeled_commit=self.commit_id)
                        for tag in self.tags
                    ),
                ),
                committed_revision=CommittedRevisionAxis(
                    commit_id=self.commit_id, branch=self.branch
                ),
                current_worktree=CurrentWorktreeAxis(
                    base_commit_id=self.commit_id, worktree_clean=self.worktree_clean
                ),
            )
            object.__setattr__(self, "evidence_axes", axes)
        if not isinstance(axes, RevisionEvidenceAxes):
            raise TypeError("evidence_axes must be RevisionEvidenceAxes")
        if axes.committed_revision.commit_id != self.commit_id:
            raise ValueError("committed revision axis must match commit_id")
        if axes.committed_revision.branch != self.branch:
            raise ValueError("committed revision axis must match branch")
        if axes.current_worktree.base_commit_id != self.commit_id:
            raise ValueError("current worktree axis must reference commit_id")
        if axes.current_worktree.worktree_clean != self.worktree_clean:
            raise ValueError("current worktree axis must match cleanliness")
        if axes.tagged_release.describe != self.describe:
            raise ValueError("tagged release axis must match describe")
        if tuple(item.name for item in axes.tagged_release.tags) != self.tags:
            raise ValueError("tagged release axis must match tags")
        if any(item.peeled_commit != self.commit_id for item in axes.tagged_release.tags):
            raise ValueError("tagged release tags must peel to commit_id")


_bind_public_types(
    TagBinding,
    TaggedReleaseAxis,
    CommittedRevisionAxis,
    CurrentWorktreeAxis,
    RevisionEvidenceAxes,
    ExcludedPath,
    AssessmentRevision,
)
