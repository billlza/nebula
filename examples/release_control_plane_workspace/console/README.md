# Nebula Console

Inspect release activity for one application and channel. This repo-local macOS preview
uses a SwiftUI window and the Nebula [release service and CLI](../README.md). The service
and CLI run independently of the desktop. Execution and configuration changes stay in the CLI.

## Open the sample

On macOS 14 or later with Xcode and Swift 6, run these commands at the repository root.

```sh
bash examples/release_control_plane_workspace/console/build.sh build/console
open "build/console/Nebula Console.app"
```

Use a fresh output directory for each build. The script builds for the current architecture
and signs locally with an ad hoc identity. There is no notarization or updater.

The window opens offline with 95 projected events recorded from nine test revisions.
Select 工作流, click R8 and search for `workflow_run_completed` with ⌘F. Select the result
and use 查看同一修订 to see the surrounding activity. The chart and counts cover the loaded
page. Filters, sort order and related events apply within that page. Identifiers determine
event order. Times are displayed in the local time zone.

## Inspect your own data

- **Offline** — From the workspace directory, run the following with a scoped reader token
  supplied through the CLI's `APP_TOKEN` environment. Keep the token out of command arguments.
  The CLI prints diagnostics on failure, so import the file only after a successful exit.

  ```sh
  umask 077
  nebula run apps/ctl --run-gate none -- audit snapshot --app control-plane --channel prod \
    --url http://127.0.0.1:40480 --json > activity.json
  ```

  Import the JSON with ⌘O. ⌘S exports the entire loaded page even when filters are active.
  Only projected fields are written. Scope, identifiers and timing can still be sensitive.
  Protect exported files and verify their provenance. Snapshots carry no signature.
- **Local service** — Enable `APP_AUTH_REQUIRED=1` and limit reader access to the intended
  app and channel. Verify that a trusted service owns the port before providing a credential.
  ⌘K connects to 127.0.0.1 only. Use HTTP only for a trusted local read-only session.
  Loopback alone does not authenticate the server.
  The client keeps the token in memory for the connection, refuses redirects, disables
  cookies and response caching, and limits requests to 4 seconds of inactivity and 8 seconds
  per request. Refresh with ⌘R or page back to older events. Disconnect to clear the session.
  Access denial, TLS trust failure or a scope mismatch clears the page. Other refresh errors leave the previous
  timestamped page visible with an error. History alone cannot establish current service health.

## Monitoring

Open 运行监控 to sample `/healthz` and `/readyz` without credentials. When ready, the
client reads the scoped review projection to test the data plane. A live listener may be
draining or unable to read the database. A missing release is a valid empty result only
when the authorized query succeeds. The chart records whole sampling cycles and includes
failed samples in the count. The median uses only cycles where all three checks passed.

The window keeps up to 60 observations in memory. Choose manual checks or a delay of 5,
15 or 30 seconds between checks. Automatic sampling pauses outside the foreground monitor,
during confirmation, and after three consecutive failed checks. Use 立即检查 to refresh.
Changing sources clears prior observations. Import independent evidence in 独立监督 and
恢复演练. See [record collection](../deploy/operations/README.md#console-evidence).
The built-in records describe isolated tests and are never a live signal.

## First decisions

1. Use an authenticated service behind a trusted local HTTPS terminator. Verify that the
   certificate contains an IP subject alternative name for 127.0.0.1. System trust is the
   default. A private DER CA certificate selected from a trusted source replaces the system
   anchors only within this session. No keychain change is required. Never choose a private key.
2. In ⌘K select HTTPS, explicitly enable approvals and provide a scoped credential.
   The service enforces `APP_AUTH_REQUIRED=1`, `release.read` and `approval.read` for review,
   plus `approval.decide` for the decision. The activity feed also requires `audit.read`.
   The backend runs HTTP. Keep the backend private and protect its ingress separately.
   The HTTPS restriction is enforced by this client.
3. Independently verify the release contents and configuration. Only the current pending
   revision from a successful check less than 30 seconds old can be submitted. Open
   审批此修订, choose a reason and type the displayed revision (for example `R5`).
   A decision may advance or stop a waiting workflow. The console cannot overwrite it.
   The existing CLI decision endpoint continues to support subsequent decisions.
4. Confirm the receipt against the activity feed. The client never automatically resends
   a decision. If a response is lost or reconciliation fails after commit, the result is
   unknown. Check the current decision and audit before reconnecting. Do not blindly retry.

`GET /v1/releases/:app/:channel/review` returns a `nebula.release.review.v1` envelope
with app, channel, server time, `can_decide` and `entry` (null only for an empty scope).
Pass the four displayed target fields unchanged to `POST` on the same path, together with
the app and channel. The request body is limited to 2 KiB. Use a single quoted
`If-Match` tag such as `"5"`. Keep the decision and reason paired.

| Decision | Reason |
|---|---|
| `approved` | `checks_verified` |
| `rejected` | `missing_evidence` or `change_risk` |

The target fields are `revision_id`, `version`, `config_revision` and `updated_unix_ms`.
A changed target or an existing decision produces 409, a missing or duplicated tag
produces 428. The server checks permissions and scope on each request. SQLite uses
an immediate transaction. PostgreSQL takes a per-scope session advisory lock before
the transaction snapshot and locks the release row before comparing. Use dedicated
direct libpq sessions. Transaction pooling is unsupported. The advisory lock lasts
through transaction ownership and is released by connection close.

The service processes requests serially. Approval writes on both routes use a
250 ms SQLite busy timeout or a PostgreSQL lock timeout of at most 250 ms,
preserving shorter PostgreSQL limits. This limits individual waits on those
connections. It does not bound connection setup, a full request or multiple
queued requests. A blocked writer can still delay the same process's health
checks. Use independent supervision. The approval and its audit event commit
together, followed by workflow reconciliation. On a server error, check the
current decision and audit before taking further action.

## Activity contract and verification

`GET /v1/releases/:app/:channel/activity/:cursor` requires authentication and the same
scoped audit permission as `audit list`. Both segments follow the workspace path rules and
have a 96-byte limit. Use `latest` or a canonical positive decimal event ID as an exclusive
upper bound. The response carries `Cache-Control: no-store` and a
`nebula.release.activity.v1` envelope with app, channel, snapshot time in `unix_ms`,
`events` and `has_more`. Each page contains at most 100 events in descending ID order.
If more exist, pass the last ID to fetch the next page. The service projects only
`event_id`, `event_kind`, `release_revision_id`, `apply_run_id` and `unix_ms`.
The original full audit endpoint is unchanged. The console limits files and responses to
64 KiB and accepts only regular files with no final symbolic link.

Startup migration 15 indexes scoped audit events. Migration 16 adds
`approval_revision_latest` on app, channel, release revision and descending decision ID.
Before upgrading large stores, back up and budget for initial index creation and write
locking. SQLite is the default. PostgreSQL remains a repo-local preview.

- `TST-222` covers authenticated CLI export and denial on SQLite.
- `TST-267` compares the CLI and API and exercises concurrent first decisions on PostgreSQL.
- `TST-344` checks migration and restart, permission boundaries, index selection and paging
  across concurrent additions. On macOS it also compiles the app with warnings as errors
  and exercises the Swift client, selection model, trust checks, concurrent decisions,
  restore drill and lost receipts against isolated services. The TLS fixture requires OpenSSL.
