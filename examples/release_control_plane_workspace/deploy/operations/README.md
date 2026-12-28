# Operations Runbook

This runbook is the narrow backup/restore/upgrade handoff for the current release-control-plane
sample. It covers both supported preview data planes:

- default SQLite state under `APP_STATE_DIR`
- opt-in Postgres state with `APP_DATA_BACKEND=postgres`

It is intentionally not a built-in backup service, migration framework, database operator, or
cross-database replication story.

## Data Plane Selection

SQLite remains the default:

```bash
APP_DATA_BACKEND=sqlite
APP_STATE_DIR=/var/lib/release-control-plane
```

The active SQLite database file is:

```text
$APP_STATE_DIR/release-control-plane.db
```

Postgres is preview and must be opted in explicitly:

```bash
APP_DATA_BACKEND=postgres
APP_POSTGRES_PREVIEW=1
APP_POSTGRES_DSN='postgresql://user:pass@host:5432/release_control_plane'
# Or prefer APP_POSTGRES_DSN_FILE=/run/release-control-plane-secrets/postgres.dsn
APP_AUTH_REQUIRED=1
```

Do not enable both data planes, do not dual-write, and do not expect automatic SQLite-to-Postgres
migration. Pick one data plane per service deployment.

## SQLite Backup

Use a stopped-service backup for this sample. The app can run with WAL enabled, so copying only the
main `.db` file while the process is running is not a safe handoff.

Host `systemd` flow:

```bash
sudo touch /run/release-control-plane/drain
sudo systemctl stop release-control-plane
sudo install -d -m 0700 /var/backups/release-control-plane
sudo cp -a /var/lib/release-control-plane/release-control-plane.db* \
  /var/backups/release-control-plane/
sudo systemctl start release-control-plane
```

Kubernetes flow:

```bash
kubectl -n release-control-plane scale statefulset/release-control-plane --replicas=0
kubectl -n release-control-plane wait --for=delete pod/release-control-plane-0 --timeout=120s
# Take a storage-provider VolumeSnapshot of the release-control-plane-state PVC here.
kubectl -n release-control-plane scale statefulset/release-control-plane --replicas=1
kubectl -n release-control-plane rollout status statefulset/release-control-plane
```

If your storage platform does not provide PVC snapshots, run an operator-owned copy from a temporary
maintenance Pod while the StatefulSet is scaled down.

## SQLite Restore

Restore with the service stopped, then restart and verify `/healthz`, `/readyz`, and a CLI read path.

Host `systemd` flow:

```bash
sudo systemctl stop release-control-plane
sudo install -d -m 0750 -o nebula -g nebula /var/lib/release-control-plane
sudo cp -a /var/backups/release-control-plane/release-control-plane.db* \
  /var/lib/release-control-plane/
sudo chown nebula:nebula /var/lib/release-control-plane/release-control-plane.db*
sudo systemctl start release-control-plane
nebula run apps/ctl --run-gate none -- status --url http://127.0.0.1:40480 --token "$APP_READ_TOKEN"
```

Kubernetes restore uses your storage provider's restore-from-snapshot mechanism, then:

```bash
kubectl -n release-control-plane rollout restart statefulset/release-control-plane
kubectl -n release-control-plane rollout status statefulset/release-control-plane
```

## Postgres Backup

Postgres backup is operator-owned. The Nebula service does not run `pg_dump` for you.

Recommended logical backup:

```bash
pg_dump --format=custom --no-owner --no-privileges \
  --file release-control-plane.pgcustom \
  "$APP_POSTGRES_DSN"
```

Keep the DSN out of shell history where possible. In production, prefer `APP_POSTGRES_DSN_FILE`,
your platform's secret manager, or a protected environment file readable only by the operator
account.

## Postgres Restore

Restore into an empty database or a maintenance window. Stop the Nebula service first so it does not
write while the restore is running.

```bash
sudo systemctl stop release-control-plane
pg_restore --clean --if-exists --no-owner --no-privileges \
  --dbname "$APP_POSTGRES_DSN" \
  release-control-plane.pgcustom
sudo systemctl start release-control-plane
nebula run apps/ctl --run-gate none -- status --url http://127.0.0.1:40480 --token "$APP_READ_TOKEN"
```

For Kubernetes, rotate/update the Secret containing the DSN if the target database changes, then
restart the StatefulSet so the process takes a fresh startup snapshot.

## Upgrade And Migration

The service runs official package migrations during startup. Treat migration as part of rollout:

1. Back up the active data plane first.
2. Check the migration status in staging or rollout automation before applying a new binary.
3. Start only one service instance against the data plane.
4. Let startup migrations run.
5. Restart once against the same data plane to verify split migration slices are idempotent.
6. Verify `/healthz`, `/readyz`, `ctl status`, and one read path such as `ctl release list`.

The official Postgres preview package exposes a read-only `Connection_migration_status(...)` helper
for rollout tooling. It returns `current_version`, `target_version`, `pending_count`,
`history_issue_count`, `safe_to_apply`, `status`, `pending`, and `history_issues`. Treat
`status=history_mismatch` or `safe_to_apply=false` as a hard stop and restore from a known-good
backup or investigate the schema history before starting the service.

If startup fails during migration, keep the failed logs, do not keep retrying blindly, and restore
from the pre-upgrade backup before rolling back the binary.

Schema downgrade is not supported by either data package. Rollback means restoring a backup taken
before the migration and then starting the older binary.

The current migration runner supports split migration slices: restarting after the database has
advanced through later store modules must not make earlier migration slices look like a downgrade.
It still rejects missing or renamed migration history for any version supplied by the running binary.

## Drain, Health, And Logs

The `systemd` env example wires the service to `NEBULA_DRAIN_FILE=/run/release-control-plane/drain`
and `NEBULA_SHUTDOWN_FILE=/run/release-control-plane/shutdown`. Use the drain file before planned
maintenance so readiness can fail before you stop the process:

```bash
sudo touch /run/release-control-plane/drain
curl -fsS http://127.0.0.1:40480/healthz
curl -fsS http://127.0.0.1:40480/readyz || true
sudo systemctl stop release-control-plane
```

After restart, remove the drain file and verify both health paths plus one authenticated CLI read:

```bash
sudo rm -f /run/release-control-plane/drain
curl -fsS http://127.0.0.1:40480/healthz
curl -fsS http://127.0.0.1:40480/readyz
nebula run apps/ctl --run-gate none -- status --url http://127.0.0.1:40480 --token "$APP_READ_TOKEN"
```

Observe logs are JSON events on stderr. The host unit appends them to
`/var/log/nebula/release-control-plane.observe.ndjson`, and
`deploy/logrotate/release-control-plane.observe` rotates that file with `copytruncate`. Container
and Kubernetes deployments should collect the same stdout/stderr stream through the platform log
collector instead of adding an in-container logrotate sidecar.

## Common Failure Triage

Keep startup failures explicit. Do not paper over them with broad fallback defaults:

- App-level config and mounted-secret inputs use the preview `official/nebula-config` package;
  startup/preflight diagnostics for secret-bearing values must stay redacted.
- APP_*_TOKEN and APP_*_TOKEN_FILE for the same role are mutually exclusive.
- Missing mounted token files are deployment errors when `APP_AUTH_REQUIRED=1`.
- Worker and outbox routes need `APP_WORKER_TOKEN_FILE` or `APP_WORKER_TOKEN` for dedicated workers.
- Postgres remains preview and requires `APP_DATA_BACKEND=postgres`, `APP_POSTGRES_PREVIEW=1`, and
  `APP_POSTGRES_DSN` or `APP_POSTGRES_DSN_FILE`.
- External broker relay remains preview and requires `APP_EXTERNAL_BROKER_PREVIEW=1`,
  `APP_EXTERNAL_BROKER_URL`, auth, and worker credentials.
- If migrations report `history_mismatch`, stop rollout and restore or investigate the schema
  history before retrying.

## Publishable Internal-App Verification

Before handing this sample to a production-like environment, run the repo-level publishable standard
smoke from the Nebula checkout:

```bash
python3 scripts/verify_release_control_plane_standard.py --binary ./build/nebula
```

The verification copies this workspace into an isolated scratch directory, rewrites repo-local path
dependencies to the current checkout, starts the service on an ephemeral localhost port, and runs
the same operator-facing CLI path a deployment uses. It validates:

- clean workspace fetch and service build
- service startup, `/healthz`, `/readyz`, and CLI `status`
- auth `whoami`
- config put/get and release put/get
- approval plus `release apply`
- workflow worker claim/heartbeat/complete for `apply_release`
- broker outbox claim/complete for `workflow.run.created`
- audit list evidence for release, approval, and apply activity
- deploy/runbook asset fragments for systemd/container/k8s handoff

This is a smoke standard, not a load test or a claim that preview lanes are GA. Keep the deeper
focused contract tests for schedules, shell sidecars, deploy sidecars, Postgres preview, policy
authz, and lease concurrency as separate gates.

## Non-Claims

- No automatic SQLite-to-Postgres migration.
- No online backup API.
- No connection pool.
- No ORM/query DSL.
- No multi-writer SQLite story.
- No built-in Postgres operator.

## Console evidence

The [macOS console](../../console/README.md) reads manager and drill records independently
of the release API. A stopped service can still be inspected. All records are offline and
unsigned. Confirm provenance and capture time before using them for diagnosis. Treat unit
names, resource limits and timing as private operational data. Use a fresh output path.

### Supervisor snapshot

Run on the Linux host as an operator with read access to the local systemd manager.
From this operations directory, use the system service name by default.

```sh
python3 -IB supervisor_snapshot.py supervisor.json
```

For a user service, add `--user --unit name.service`. The exporter queries a fixed list
of properties with a five-second timeout. It needs no worker credentials and issues no
manager changes. Missing properties, an unloaded unit, a different identity or a failed
command produce a nonzero exit. The target file is created exclusively with mode 0600.
The `nebula.supervisor.snapshot.v1` record excludes environment values, PIDs and journal
text. Import it in 独立监督. A null gauge means no reading, and `infinity` means no limit.
Heartbeat age is measured at collection on the same host. Stored descriptor counts alone
cannot establish socket identity, request continuity or end-to-end readiness.

### Isolated recovery drills

Run from the repository root. These commands use disposable tests. The SQLite drill accepts
the release **service binary** built for the local host. It starts isolated instances,
creates test revisions, stops the source, uses the SQLite backup API, restores into a fresh
directory, runs integrity and foreign key checks and verifies the recovered service, events,
approval and permission boundaries. It does not open an operator's backup or production state.

```sh
python3 -IB -W error tests/lib/recovery_drill.py sqlite /path/to/service/main.out restore.json
```

The systemd drill is only for a disposable Linux VM with an unprivileged user manager,
delegated cgroup v2, systemd 254+ and the **test worker** built by
`tests/cases/test/TST-420-service-memory-pressure/verify.py`. It intentionally stops
and kills transient test processes and exercises a cgroup OOM. Never pass the release
service or run this drill on a production host. Copy the reporter and the
`TST-420-service-memory-pressure/systemd_recovery.py` script with the same relative layout.

```sh
python3 -IB -W error tests/lib/recovery_drill.py systemd /path/to/test/worker supervision.json
```

Import `nebula.recovery.drill.v1` records in 恢复演练. Check the command's exit status.
Only completed stages appear in a failed run. Durations include setup and verification
within each stage. They are neither service latency nor production recovery objectives.
Queued connections can survive via the stored listener. Already accepted requests may
be lost. Neither drill performs production failover or proves production recovery.
