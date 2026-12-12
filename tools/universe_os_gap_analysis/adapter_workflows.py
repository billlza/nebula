"""Fail-closed extraction of jobs and artifacts from repository workflows."""

from __future__ import annotations

import re

from .adapter_io import InventoriedSourceReader
from .adapter_models import WorkflowArtifactDefinition, WorkflowJobDefinition
from .adapter_validation import dependency_cycle, fail, reject_duplicate_values
from .models import SourceInventoryEntry

_WORKFLOW_ID = re.compile(r"^[A-Za-z0-9_.-]+$")


def parse_workflow(
    reader: InventoriedSourceReader, entry: SourceInventoryEntry
) -> tuple[WorkflowJobDefinition, ...]:
    """Parse one inventoried workflow without consulting CI state."""

    path = str(entry.path)
    lines = reader.text(entry).splitlines()
    if any("\t" in line[: len(line) - len(line.lstrip())] for line in lines):
        fail(
            "INV-WORKFLOW-PARSE",
            "tabs are not allowed in YAML indentation",
            "parse-workflow",
            path,
        )
    jobs_rows = [
        index
        for index, line in enumerate(lines)
        if re.fullmatch(r"\s*jobs:\s*(?:#.*)?", line)
    ]
    if len(jobs_rows) != 1:
        fail(
            "INV-WORKFLOW-SCHEMA",
            "workflow must contain exactly one jobs mapping",
            "parse-workflow",
            path,
        )
    jobs_row = jobs_rows[0]
    jobs_indent = _indent(lines[jobs_row])
    starts: list[tuple[int, int, str]] = []
    child_indent: int | None = None
    block_scalar_indent: int | None = None
    for index in range(jobs_row + 1, len(lines)):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = _indent(line)
        if block_scalar_indent is not None:
            if indent > block_scalar_indent:
                continue
            block_scalar_indent = None
        if indent <= jobs_indent:
            break
        if re.search(r"[>|][-+]?\s*(?:#.*)?$", stripped):
            block_scalar_indent = indent
        match = re.match(r"^\s*([A-Za-z0-9_.-]+):(?:\s|$)", line)
        if match:
            if child_indent is None:
                child_indent = indent
            if indent == child_indent:
                job_id = match.group(1)
                if not _WORKFLOW_ID.fullmatch(job_id):
                    fail(
                        "INV-WORKFLOW-SCHEMA",
                        f"invalid workflow job ID: {job_id}",
                        "parse-workflow",
                        path,
                    )
                starts.append((index, indent, job_id))
    if not starts:
        fail(
            "INV-WORKFLOW-SCHEMA",
            "workflow jobs mapping is empty",
            "parse-workflow",
            path,
        )
    reject_duplicate_values(
        (item[2] for item in starts),
        "INV-WORKFLOW-DUPLICATE",
        "workflow job",
        "parse-workflow",
        path,
    )

    jobs: list[WorkflowJobDefinition] = []
    for position, (start, _indentation, job_id) in enumerate(starts):
        end = (
            starts[position + 1][0]
            if position + 1 < len(starts)
            else _workflow_block_end(lines, start, jobs_indent)
        )
        block = lines[start:end]
        jobs.append(
            WorkflowJobDefinition(
                workflow_path=path,
                job_id=job_id,
                workflow_category=entry.category,
                dependency_job_ids=_workflow_needs(block, path, job_id),
                artifacts=_workflow_artifacts(block, path, job_id),
            )
        )
    known = {item.job_id for item in jobs}
    for job in jobs:
        for dependency in job.dependency_job_ids:
            if dependency not in known:
                fail(
                    "INV-WORKFLOW-REFERENCE",
                    f"workflow job {job.job_id} needs unknown job {dependency}",
                    "validate-workflow-dependencies",
                    path,
                )
            if dependency == job.job_id:
                fail(
                    "INV-WORKFLOW-REFERENCE",
                    f"workflow job {job.job_id} needs itself",
                    "validate-workflow-dependencies",
                    path,
                )
    cycle = dependency_cycle(
        {item.job_id: item.dependency_job_ids for item in jobs}
    )
    if cycle:
        fail(
            "INV-WORKFLOW-REFERENCE",
            "workflow dependency cycle: " + " -> ".join(cycle),
            "validate-workflow-dependencies",
            path,
        )
    return tuple(sorted(jobs, key=lambda item: item.job_id))


def _workflow_block_end(lines: list[str], start: int, jobs_indent: int) -> int:
    for index in range(start + 1, len(lines)):
        if (
            lines[index].strip()
            and not lines[index].lstrip().startswith("#")
            and _indent(lines[index]) <= jobs_indent
        ):
            return index
    return len(lines)


def _workflow_needs(block: list[str], path: str, job_id: str) -> tuple[str, ...]:
    values: list[str] = []
    for line in block[1:]:
        match = re.match(r"^\s*needs:\s*(.*?)\s*(?:#.*)?$", line)
        if not match:
            continue
        raw = match.group(1).strip()
        if not raw:
            fail(
                "INV-WORKFLOW-SCHEMA",
                f"workflow job {job_id} has unsupported empty needs",
                "parse-workflow-needs",
                path,
            )
        if raw.startswith("[") and raw.endswith("]"):
            values.extend(
                item.strip().strip("'\"")
                for item in raw[1:-1].split(",")
                if item.strip()
            )
        else:
            values.append(raw.strip("'\""))
    reject_duplicate_values(
        values,
        "INV-WORKFLOW-DUPLICATE",
        "workflow dependency",
        "parse-workflow-needs",
        path,
    )
    if not all(_WORKFLOW_ID.fullmatch(value) for value in values):
        fail(
            "INV-WORKFLOW-SCHEMA",
            f"workflow job {job_id} has invalid needs",
            "parse-workflow-needs",
            path,
        )
    return tuple(values)


def _workflow_artifacts(
    block: list[str], path: str, job_id: str
) -> tuple[WorkflowArtifactDefinition, ...]:
    artifacts: list[WorkflowArtifactDefinition] = []
    for index, line in enumerate(block):
        if not re.search(r"uses:\s*actions/upload-artifact@", line):
            continue
        uses_indent = _indent(line)
        name: str | None = None
        paths: list[str] = []
        cursor = index + 1
        while cursor < len(block):
            current = block[cursor]
            stripped = current.strip()
            indent = _indent(current)
            if stripped.startswith("-") and indent <= uses_indent:
                break
            key = re.match(r"^\s*(name|path):\s*(.*?)\s*$", current)
            if key and indent > uses_indent:
                value = key.group(2)
                if key.group(1) == "name":
                    name = value.strip().strip("'\"")
                elif value not in {"|", ">", "|-", ">-"}:
                    paths.append(value.strip().strip("'\""))
                else:
                    scalar_indent = indent
                    cursor += 1
                    while cursor < len(block) and (
                        not block[cursor].strip()
                        or _indent(block[cursor]) > scalar_indent
                    ):
                        candidate = block[cursor].strip()
                        if candidate and not candidate.startswith("#"):
                            paths.append(candidate)
                        cursor += 1
                    continue
            cursor += 1
        if not name:
            fail(
                "INV-WORKFLOW-ARTIFACT-SCHEMA",
                f"upload-artifact step in job {job_id} has no name",
                "parse-workflow-artifacts",
                path,
            )
        if not paths:
            fail(
                "INV-WORKFLOW-ARTIFACT-SCHEMA",
                f"upload-artifact step in job {job_id} has no path",
                "parse-workflow-artifacts",
                path,
            )
        artifacts.append(WorkflowArtifactDefinition(name=name, paths=tuple(paths)))
    reject_duplicate_values(
        (item.name for item in artifacts),
        "INV-WORKFLOW-DUPLICATE",
        "workflow artifact name",
        "parse-workflow-artifacts",
        path,
    )
    return tuple(sorted(artifacts, key=lambda item: item.name))


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


__all__ = ["parse_workflow"]
