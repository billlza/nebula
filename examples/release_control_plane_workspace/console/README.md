# Nebula Console

Inspect release activity for one application and channel. This repo-local macOS preview
uses a SwiftUI window and the Nebula [release service and CLI](../README.md). The service
and CLI can run without Swift. Approval, execution and configuration changes stay in the CLI.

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
  ⌘K connects over HTTP to 127.0.0.1 only. Loopback does not authenticate the server.
  The client keeps the token in memory for the connection, refuses redirects, disables
  cookies and response caching, and limits requests to 4 seconds of inactivity and 8 seconds
  overall. Refresh with ⌘R or page back to older events. Disconnect to clear the session.
  Access denial or a scope mismatch clears the page. Other refresh errors leave the previous
  timestamped page visible with an error. History alone cannot establish current service health.

## Service contract and verification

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

Startup migration 15 adds the `audit_activity_scope` index on app, channel and event ID.
Before upgrading large stores, back up and budget for initial index creation and write
locking. SQLite is the default. PostgreSQL remains a repo-local preview.

- `TST-222` covers authenticated CLI export and denial on SQLite.
- `TST-267` compares the CLI and API on PostgreSQL.
- `TST-344` checks migration and restart, permission boundaries, index selection and paging
  across concurrent additions. On macOS it also compiles the app with warnings as errors
  and exercises the Swift client and selection model against an isolated service.
