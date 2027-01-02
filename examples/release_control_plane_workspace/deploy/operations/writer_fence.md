# PostgreSQL writer handover

This opt-in release-control-plane preview coordinates application hosts against **one**
writable PostgreSQL primary. It requires independently managed database availability,
an accurate database clock and separate worker, observer and operator credentials.
The database must outlive loss of either application host. Two writable databases,
a compromised owner or observer, and replayed external tasks are outside this design.

## Install once, offline

1. Use a dedicated database and trusted `public` schema. Provision a non-login
   `plane_owner` owning the database and application tables. Give the operator
   permission to assume that role. Create separate unprivileged NOLOGIN groups
   `plane_writer` and `plane_observer`. Remove PUBLIC create and temporary-object
   rights and unexpected default grants. Never use a superuser to own the functions.
2. Bootstrap the schema once using the matching unfenced service as the owner in
   an isolated maintenance environment. Require application authentication and
   the PostgreSQL preview flag. Stop that process and verify the 14 migrations
   and current revisions before proceeding. No worker receives this DSN.
3. As the owner, run `psql -X -v ON_ERROR_STOP=1 'service=plane_owner' -f writer_fence.sql`.
   The installation transaction creates the guard, attaches statement triggers to all
   14 data tables and grants the writer group restricted data and sequence access.
   Use a profile that assumes the owner role on connect. Do not rerun against a live
   installation or grant worker roles DDL, TRUNCATE, SET ROLE to privileged identities,
   replication or trigger control. Audit membership and permissions before promotion.
4. For **each** appointment use fresh, unprivileged, login-only credentials, one
   inheriting `plane_writer` and the other `plane_observer`. Never rename, share,
   or recycle them. Restrict each login to its database and host. Use authenticated
   TLS with server identity verification for remote database sessions. Require direct,
   session-preserving connections and keep credentials in separate mounted files.
   Bound connect and transport timeouts, lock waits, statement time and idle open
   transactions below the operational recovery budget. The lab uses a 3 s connect
   timeout, 5 s statement timeout and 15 s idle transaction timeout.

## Candidate and supervision

Configure the candidate's service with `APP_DATA_BACKEND=postgres`,
`APP_POSTGRES_PREVIEW=1`, `APP_AUTH_REQUIRED=1`, the normal independent role secrets,
`APP_POSTGRES_DSN_FILE` for its writer login and `APP_WRITER_EPOCH` set to the next
positive decimal generation. Keep the existing watchdog and FD store enabled.
The candidate checks installed migrations and trigger coverage without attempting
migrations or backfill. It can start before nomination. Keep it out of rotation.

Use separate, unprivileged accounts for the worker and observer. **Do not run
the worker as root.** The base system unit assumes host provisioning. Before
enabling this profile set a dedicated worker User and Group in a drop-in,
provide access only to its own state, logs, runtime files and credentials,
and verify that it cannot read the observer credentials or modify the observer
program. Keep both the program and the unit templates under operator control.

Install the [observer service](../systemd/release-plane-observer@.service) and
[timer](../systemd/release-plane-observer@.timer) together. The timer schedules a
bounded observation 5 s after the previous invocation ends. The service uses a
dynamic identity and a private systemd credential. Provide a protected libpq
service file with an `[observer]` section at `/etc/nebula/observer-1.conf` for
epoch 1. The observer needs read access to the systemd unit state, Python 3.11+,
psql and its own database login. It needs no service control privileges.
Stop the old timer and any in-flight observation before a planned handover.

The default 90 s worker watchdog reports progress about every 30 s. The example
accepts only a manager observation younger than 35 s. Use the default 45 s lease
with these intervals. A repeated pulse returns `unchanged` without moving the deadline.
Only `renewed` confirms extension. A missing worker, stale observation, invalid FD
store, inaccessible manager, timeout or ambiguous reply is an error. Alert on errors
and on missed renewals from outside the host. Check the database deadline before
acting on an ambiguous result. Do not retry a failed promotion automatically.
After expiry, stop the timer and provision a new appointment. The timer can share
the local manager's failure because only PostgreSQL can extend or honor the lease.

## Promote and verify

Check the old host, active transaction and database health independently. Drain
and stop the previous worker and observer if reachable. Resolve any unconfirmed
external effects before replay. Never promote based solely on a failed ping.
The operator reads the current generation and deadline on the primary, then
submits that exact generation once. The example assumes a fresh installation,
new logins `writer_a` and `observer_a`, and a candidate configured for generation 1.

```sql
SELECT epoch, expires, clock_timestamp() FROM plane_guard.authority;
BEGIN;
SET LOCAL lock_timeout = '2s';
SELECT plane_guard.nominate(0, 'writer_a', 'observer_a');
COMMIT;
```

A live appointment, unexpected generation, reused identity or lock timeout blocks
handover. Check the transaction result before enabling the observer. Each candidate
starts disarmed. Start the matching timer after the commit. For generation 1 use
`systemctl start release-plane-observer@1.timer`. Check the matching service
journal for renewal results. The first fresh observation enables service.
Route only after
`/readyz`, authenticated revision and history checks, and denied access tests pass.
The old service must return 503 for data requests even if its `/healthz` still answers.
After handover revoke old database connections and retire both credentials.

A worker opening a new storage connection rechecks authority. Non-health requests
pay a separate admission connection. Restrict and rate-limit ingress, including
readiness probes. Measure connection overhead at the intended load. SQL triggers
also check the session login, generation, supervisor progress, database start time
and expiry. A shared row lock lasts through commit or rollback, so an admitted
transaction can finish after expiry while the next nomination waits or times out.
See PostgreSQL's [row locks](https://www.postgresql.org/docs/current/explicit-locking.html)
and [database clocks](https://www.postgresql.org/docs/current/functions-datetime.html).

Loss of the database closes admission. A database restart invalidates the former
grant. A clock anomaly, database takeover or restore requires external fencing and
operator verification. Keep the two primaries from serving concurrently. Use the
[data-only recovery procedure](README.md#postgres-restore) and new identities.
There is no automatic election, consensus protocol or exactly-once execution
of external jobs, broker messages or webhooks.
