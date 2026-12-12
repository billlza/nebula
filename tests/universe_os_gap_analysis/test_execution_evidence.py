from __future__ import annotations

import dataclasses
import hashlib
import tempfile
import unittest
from pathlib import Path

from tests.universe_os_gap_analysis.test_adapters import _write_adapter_fixture
from tests.universe_os_gap_analysis.test_inventory import _revision
from tools.universe_os_gap_analysis import adapt_repository_evidence, collect_evidence
from tools.universe_os_gap_analysis.execution import (
    ExecutionArtifactReference,
    ExecutionEvidence,
    ExecutionOutcome,
    ExecutionRevisionSnapshot,
    ExecutionValidationState,
)
from tools.universe_os_gap_analysis.inventory import discover_source_inventory
from tools.universe_os_gap_analysis.models import (
    EvidenceKind,
    EvidenceStatus,
    ExecutionState,
    RevisionOrigin,
    VerificationState,
)


def _execution_evidence(*, with_artifact: bool, revision=None) -> ExecutionEvidence:
    snapshot = (
        ExecutionRevisionSnapshot.from_revision(revision)
        if revision is not None
        else ExecutionRevisionSnapshot(
            commit_id="c" * 40,
            branch="main",
            version="1.0.0",
            repository_root_id="root-abc",
            fingerprint_algorithm="sha256",
            worktree_fingerprint="f" * 64,
            tracked_diff_hash="a" * 64,
            untracked_path_set_hash="b" * 64,
        )
    )
    empty = hashlib.sha256(b"").hexdigest()
    if with_artifact:
        artifact = ExecutionArtifactReference(
            path="executions/execution-evidence-xyz.stdout",
            sha256=empty,
            observed_stream_sha256=empty,
            byte_count=0,
            observed_byte_count=0,
            truncated=False,
        )
        return ExecutionEvidence(
            id="execution-evidence-xyz",
            command_id="TST-001-sample",
            argv_digest=empty,
            redacted_command=("bin",),
            platform=None,
            environment=None,
            outcome=ExecutionOutcome.SUCCEEDED,
            execution_state=ExecutionState.VALIDATED,
            validation_state=ExecutionValidationState.VALIDATED,
            exit_status=0,
            stdout_artifact=artifact,
            stderr_artifact=None,
            before_revision=snapshot,
            after_revision=snapshot,
            detail="ok",
        )
    return ExecutionEvidence(
        id="execution-evidence-disabled",
        command_id="TST-001-sample",
        argv_digest=None,
        redacted_command=(),
        platform=None,
        environment=None,
        outcome=ExecutionOutcome.DISABLED,
        execution_state=ExecutionState.NOT_RUN,
        validation_state=ExecutionValidationState.NOT_RUN,
        exit_status=None,
        stdout_artifact=None,
        stderr_artifact=None,
        before_revision=None,
        after_revision=None,
        detail="local execution is disabled",
    )


class ExecutionEvidenceCollectionTests(unittest.TestCase):
    def test_execution_artifact_becomes_a_complete_record(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            result = collect_evidence(
                revision,
                inventory,
                bundle,
                (_execution_evidence(with_artifact=True, revision=revision),),
            )
        group = result.records_for("execution:TST-001-sample")
        self.assertEqual(len(group), 1)
        record = group[0]
        self.assertIs(record.evidence_kind, EvidenceKind.TEST_EXECUTION)
        self.assertIs(record.status, EvidenceStatus.EXPERIMENTAL)
        self.assertEqual(
            tuple(str(ref) for ref in record.scope.capability_ids),
            ("domain-fixture",),
        )
        # Execution artifacts always carry an execution-artifact origin, never a
        # fabricated tagged-release or worktree origin.
        self.assertIs(record.origin, RevisionOrigin.EXECUTION_ARTIFACT)
        self.assertIs(record.verification_state, VerificationState.VALIDATED)
        self.assertEqual(
            str(record.source_path), "executions/execution-evidence-xyz.stdout"
        )

    def test_disabled_or_not_run_execution_produces_no_record(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            without = collect_evidence(revision, inventory, bundle)
            disabled = collect_evidence(
                revision, inventory, bundle, (_execution_evidence(with_artifact=False),)
            )
        # A disabled/not-run command yields no positive artifact, so it is not
        # evidence of any capability and must not appear as a record.
        self.assertEqual(
            {str(r.id) for r in disabled.records},
            {str(r.id) for r in without.records},
        )

    def test_unbound_successful_execution_stays_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            unbound = dataclasses.replace(
                _execution_evidence(with_artifact=True, revision=revision),
                command_id="TST-777-unbound",
            )
            result = collect_evidence(
                revision, inventory, bundle, (unbound,)
            )
        record = result.records_for("execution:TST-777-unbound")[0]
        self.assertIs(record.status, EvidenceStatus.UNKNOWN)
        self.assertEqual(record.scope.capability_ids, ())

    def test_bound_failed_execution_stays_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            failed = dataclasses.replace(
                _execution_evidence(with_artifact=True, revision=revision),
                outcome=ExecutionOutcome.NONZERO_EXIT,
                execution_state=ExecutionState.FAILED,
                validation_state=ExecutionValidationState.FAILED,
                exit_status=1,
            )
            result = collect_evidence(
                revision, inventory, bundle, (failed,)
            )
        record = result.records_for("execution:TST-001-sample")[0]
        self.assertIs(record.status, EvidenceStatus.UNKNOWN)
        self.assertEqual(record.scope.capability_ids, ())
        self.assertIs(record.verification_state, VerificationState.FAILED)

    def test_bound_execution_from_another_revision_stays_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            result = collect_evidence(
                revision,
                inventory,
                bundle,
                (_execution_evidence(with_artifact=True),),
            )
        record = result.records_for("execution:TST-001-sample")[0]
        self.assertIs(record.status, EvidenceStatus.UNKNOWN)
        self.assertEqual(record.scope.capability_ids, ())

    def test_bound_artifact_without_revision_provenance_stays_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _write_adapter_fixture(root)
            revision = _revision(clean=False)
            inventory = discover_source_inventory(root, revision)
            bundle = adapt_repository_evidence(root, inventory)
            artifact_metadata = tuple(
                dataclasses.replace(
                    record,
                    execution_state=ExecutionState.VALIDATED,
                    execution_detail="fixture producing command was validated",
                )
                if record.metadata_kind == "executable"
                and record.identity == "compiler.out.nebmeta"
                else record
                for record in bundle.artifact_metadata
            )
            result = collect_evidence(
                revision,
                inventory,
                dataclasses.replace(
                    bundle, artifact_metadata=artifact_metadata
                ),
            )
        record = result.records_for(
            "artifact:executable:compiler.out.nebmeta"
        )[0]
        self.assertIs(record.status, EvidenceStatus.UNKNOWN)
        self.assertEqual(record.scope.capability_ids, ())


if __name__ == "__main__":
    unittest.main()
