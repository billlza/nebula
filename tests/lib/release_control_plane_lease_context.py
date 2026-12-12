from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from concurrent_json_http import ConcurrentJsonHttpClient
from release_control_plane_workspace import (
    build_ctl_binary,
    build_service_binary,
    copy_example,
    fetch_workspace,
    require_success,
    run_ctl,
)


class LeaseScenarioFailure(RuntimeError):
    pass


@dataclass(frozen=True)
class LeaseTokens:
    admin: str
    writer: str
    reader: str
    worker: str

    def __post_init__(self) -> None:
        values = (self.admin, self.writer, self.reader, self.worker)
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError("lease scenario tokens must be non-empty strings")
        if len(set(values)) != len(values):
            raise ValueError("lease scenario role tokens must be distinct")


@dataclass(frozen=True)
class LeaseScenarioContext:
    binary: str
    root: Path
    service_binary: Path
    ctl_out: Path
    state_dir: Path
    tokens: LeaseTokens

    @classmethod
    def prepare(
        cls,
        repo_root: Path,
        binary: str,
        root: Path,
    ) -> LeaseScenarioContext:
        copy_example(repo_root, root)
        fetch_workspace(binary, root)
        service_binary = build_service_binary(binary, root)
        ctl_out = root / ".ctl-out"
        build_ctl_binary(binary, root, ctl_out)
        return cls(
            binary=binary,
            root=root,
            service_binary=service_binary,
            ctl_out=ctl_out,
            state_dir=root / "state",
            tokens=LeaseTokens(
                admin="admin-lease-token",
                writer="writer-lease-token",
                reader="reader-lease-token",
                worker="worker-lease-token",
            ),
        )

    def http_client(self, port: int) -> ConcurrentJsonHttpClient:
        return ConcurrentJsonHttpClient("127.0.0.1", port, self.tokens.worker)

    def validate_control_plane(self, base_url: str) -> None:
        result = run_ctl(
            self.binary,
            self.root,
            "control-plane-validate",
            "--url",
            base_url,
            out_dir=self.ctl_out,
            no_build=True,
        )
        require_success(result, "prebuilt ctl control-plane validation")

    def ctl_json(
        self,
        context: str,
        base_url: str,
        token: str,
        *args: str,
    ) -> dict[str, object]:
        result = run_ctl(
            self.binary,
            self.root,
            *args,
            "--url",
            base_url,
            "--token",
            token,
            "--json",
            out_dir=self.ctl_out,
            no_build=True,
        )
        require_success(result, context)
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise LeaseScenarioFailure(
                f"{context} returned invalid JSON: {exc}"
            ) from exc
        if type(payload) is not dict:
            raise LeaseScenarioFailure(
                f"{context} returned {type(payload).__name__}; expected object"
            )
        return payload

    def setup_workflow(
        self,
        base_url: str,
        app_name: str,
        leased_stage_names: tuple[str, ...],
    ) -> None:
        if not leased_stage_names or len(set(leased_stage_names)) != len(
            leased_stage_names
        ):
            raise ValueError("leased workflow stages must be non-empty and unique")

        config = self.ctl_json(
            "config put",
            base_url,
            self.tokens.writer,
            "config",
            "put",
            "--app",
            app_name,
            "--channel",
            "prod",
            "--key",
            "feature.flag",
            "--bool",
            "true",
            "--description",
            "lease concurrency",
        )
        config_revision = _required_positive_int(
            config,
            ("entry", "revision_id"),
            "config put",
        )
        self.ctl_json(
            "release put",
            base_url,
            self.tokens.writer,
            "release",
            "put",
            "--app",
            app_name,
            "--channel",
            "prod",
            "--version",
            "2026.04.23",
            "--config-revision",
            str(config_revision),
            "--description",
            "lease concurrency",
        )

        workflow_path = self.root / f"{app_name}-workflow.json"
        workflow_path.write_text(
            json.dumps(
                {
                    "trigger_kind": "internal_event",
                    "event_kind": "release_apply_requested",
                    "stages": [
                        {
                            "name": "approval",
                            "kind": "approval_gate",
                            "task_kind": "",
                            "timeout_s": 0,
                            "max_attempts": 0,
                            "depends_on": [],
                        },
                        *[
                            {
                                "name": stage_name,
                                "kind": "leased_task",
                                "task_kind": "apply_release",
                                "timeout_s": 30,
                                "max_attempts": 2,
                                "depends_on": ["approval"],
                            }
                            for stage_name in leased_stage_names
                        ],
                    ],
                },
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        self.ctl_json(
            "workflow put",
            base_url,
            self.tokens.admin,
            "workflow",
            "put",
            "--app",
            app_name,
            "--channel",
            "prod",
            "--if-match",
            "1",
            "--spec-file",
            str(workflow_path),
        )
        self.ctl_json(
            "approval decide",
            base_url,
            self.tokens.admin,
            "approval",
            "decide",
            "--app",
            app_name,
            "--channel",
            "prod",
            "--if-match",
            "1",
            "--decision",
            "approved",
            "--reason",
            "lease approved",
        )


def _required_positive_int(
    payload: dict[str, object],
    path: tuple[str, ...],
    context: str,
) -> int:
    value: object = payload
    for field in path:
        if type(value) is not dict or field not in value:
            raise LeaseScenarioFailure(
                f"{context} response is missing {'.'.join(path)}"
            )
        value = value[field]
    if type(value) is not int or value < 1:
        raise LeaseScenarioFailure(
            f"{context} response has invalid {'.'.join(path)}: {value!r}"
        )
    return value
