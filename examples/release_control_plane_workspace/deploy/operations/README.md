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

Use the bundled POSIX tool from this directory with Python 3.11 or later. It uses the
[SQLite backup API](https://sqlite.org/backup.html) to capture committed state including
the WAL. An online snapshot can fall behind new commits. Drain and stop the service before
the last checkpoint for a planned move. Never copy `release-control-plane.db*` into a live
or previously used directory.

```bash
sudo touch /run/release-control-plane/drain
sudo systemctl stop release-control-plane
# Run as the state owner. Both parent directories must already be private.
python3 -IB sqlite_recovery.py backup /var/lib/release-control-plane /srv/checkpoints/release-42
```

Record the printed SHA-256 with the environment, generation, capture time and last known
committed revision in an independently protected operator record. Require successful exit.
Keep a separately protected off-host copy. The digest alone cannot authenticate the author or
select the latest checkpoint. Never accept a replacement pin from the backup location.

Use trusted, stable local directories, a filesystem with hard links and directory fsync, and
enough free space for a separate database. The tool limits each image to 1 GiB and checks
a 120-second budget between backup, validation and copy steps. A blocked filesystem call
can outlast that budget. An external job timeout is still appropriate.

For Kubernetes, stop the StatefulSet and wait for the writer Pod to exit before a final
snapshot. Run the same tool in a maintenance Pod with the state volume and a separate
destination. Fence the previous writer before attaching the replacement volume.

## SQLite Restore

Take the failed host out of rotation and stop or fence all writers first. Retrieve the
approved pin independently. Supply an unused directory under a private parent owned by
the account performing recovery.

```bash
python3 -IB sqlite_recovery.py restore /srv/checkpoints/release-42 /var/lib/plane-states/recovered-42 \
  --sha256 "$APPROVED_SHA256"
```

The tool checks the pinned bytes before opening the staged copy, then verifies SQLite
integrity, foreign keys, the 14 migration names, application tables and the config and
release heads against their revisions. It publishes a checked file without replacing an
existing destination. Keep the old state for investigation. A failed or interrupted job can
leave staging files or an unconfirmed directory. Quarantine those paths, resolve the cause
and retry into a fresh destination. Never start the service against an empty recovery path.
The ordinary startup path can initialize a new database there.

Only after a successful receipt, set `APP_STATE_DIR` to the new directory and start one
isolated instance with the original access policy. Compare the approved revision and history,
test denied and authenticated access, and verify `/healthz` and `/readyz` before routing.
If validation fails, keep traffic drained. Selecting an older checkpoint requires an explicit
decision about lost commits and external side effects.

## Postgres Backup

Use an operator-only libpq service profile and a dedicated database. Keep passwords out of
commands. Capture the application data separately from identities, triggers, grants and
supervision state. Preserve the matching service version, migration history and approved
digest independently. For a planned move quiesce writers first.

```bash
pg_dump --format=custom --no-owner --no-privileges \
  --data-only --schema=public --exclude-table-data=public.__nebula_schema_migrations \
  --file release-control-plane.pgcustom 'service=plane_backup'
```

## Postgres Restore

Fence the old database and writers before switching targets. Verify the archive against
the independently approved digest. Bootstrap **a new empty dedicated database** with the
matching binary and schema owner, off the network, then stop the bootstrap service. Check
that the migration history matches the source and the application tables are empty.

```bash
pg_restore --exit-on-error --single-transaction --no-owner --no-privileges \
  --role=plane_owner --dbname 'service=plane_restore' release-control-plane.pgcustom
```

If any step fails, isolate this target. Retain the previous database and the error evidence.
For the fenced profile, install the guard afresh and use new login credentials. Never transfer
a live grant or reuse a writer or observer login from a previous database. Verify the head,
history, next sequence value, authorization and health before admitting traffic. Rotate the
mounted DSN and restart the service with the recovered target. A data-only dump cannot recover
changes committed after its snapshot or reconcile external deliveries.

## Optional cross-host writer fencing

[Writer handover](writer_fence.md) describes the opt-in PostgreSQL profile. It requires a
separate database authority, externally controlled promotion and a separate observer identity.
The default single-instance profiles do not acquire leases.

## Upgrade And Migration

Only the unfenced bootstrap runs migrations. A fenced worker performs read-only validation
and refuses pending or inconsistent schema history. Keep the operator connection and bootstrap
listener isolated. Run the owner phase before installing the guard. For a later schema change,
use a fresh target and validate trigger coverage for every new writable relation before handover.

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
- No service-exposed backup API or automatic restore.
- No connection pool.
- No ORM/query DSL.
- No multi-writer SQLite story.
- No built-in Postgres operator.
