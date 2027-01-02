# Hosted I/O fault containment

The hosted runtime must keep a recoverable failure within the operation or set
of resources that depends on it. When adding a recovery path, identify the
shared state it still depends on. Two attempts through the same failing queue
do not provide independent recovery.

## Shutdown contract

1. Invalidate the shared socket handle before making any waiter runnable.
   Repeated local close is idempotent. Schedule each registered read and write
   once. A completion already queued for delivery must recheck its owner
   before touching a descriptor that the OS may have reused.
2. Report local close as an error to a pending operation. Preserve remote EOF,
   timeout, protocol rejection and wait failures as separate outcomes.
   Attempt local release even when deregistration or shutdown reports an
   error. Never retry a native close on a descriptor number that could be
   reassigned.
3. Closing a listener stops new accepts. Existing connections and handshakes
   that already own a separate accepted socket have their own lifetimes.
   Timed accepts register an absolute steady-clock deadline on their own
   reactor wait. Readiness, cancellation, registration failure and backend
   failure retire that wait's deadline. Expiry leaves other readers on the
   same descriptor alone. An already queued event must still pass the
   handle and deadline checks before the next accept.
4. A failed TLS wait ends that operation. An interrupted handshake cannot
   establish a session. Recovery never selects plaintext, bypasses peer
   verification, relaxes message limits or automatically replays a write.
   Closing a local stream does not retract bytes already accepted by the OS.

## Shared dependencies

| Fault | Containment and observable result |
| --- | --- |
| No file descriptor for a new event queue | Compute and timers need no event queue. On POSIX, queue creation errors `EMFILE` and `ENFILE` move existing sockets to `poll`. Opening a socket may still fail. |
| Registration fails | Roll back only that watch and return the error. |
| Removing an interest fails | Report the error and retire the suspect queue. Preserve unrelated watches in the scheduler's own table. |
| POSIX queue wait reports `EBADF`, `ENOMEM` or `EAGAIN` | Switch once to `poll` for that reactor's lifetime. Preserve pending watches and recompute timer deadlines. The alternate path uses the same socket handles and needs no new queue descriptor. |
| A wait fails without an alternate path | Complete dependent waits with the native error. New waits may still register. The ninth consecutive interrupted wait also ends the batch. A successful wait or timeout resets the count. |
| A task keeps yielding | The scheduler checks pending socket events after at most 64 ready actions. Queued continuations keep FIFO order. This is a turn bound. Elapsed time depends on the queued work. |
| A resolver raises an exception | A future transports the result or exception across threads. Closing the worker's private socket wakes the reader. An early wake cannot supply a result. |

The native `Reactor::degradation()` records the cause and OS error for the
lifetime of a degraded reactor. The POSIX alternate path scans its active
sockets on each poll. Windows uses `WSAPoll` directly. The scheduler still
shares process memory, the kernel and the underlying socket stack. If those
dependencies fail together, even the alternate path may fail.

## Verification and limits

- `nebula-runtime-reactor-tests` exercises active and repeated close, queued
  readiness, HTTP framing, listener shutdown, fairness, resolver exceptions
  and a failed wait followed by a real transfer. POSIX cases add backpressure,
  stale descriptors, process-local descriptor exhaustion, interrupted waits
  and primary queue loss. Injected wait errors never supply successful events.
- `TST-418-tls-active-close` uses a real verified TLS connection, closes a
  listener with two pending accepts, expires a silent handshake, checks
  an established transfer and aborts a pending read. The official TLS package tests run on macOS and Linux.
- For new shared services, test an operation in flight, concurrent unrelated
  work, repeated shutdown, failure of the recovery path and subsequent
  progress. Record which failure was injected and which was observed directly.

This socket contract applies to sockets owned by one cooperative scheduler. It does
not add cross-thread socket ownership, preemption, cancellation of a blocking
system resolver, or recovery from process abort, allocator exhaustion,
corrupted memory or kernel failure. Independent protection against a process
failure requires a separate fault boundary outside that process.

## Internal TLS services

The preview server's timed accept has one budget covering TCP accept,
early disconnects and the TLS handshake. A peer cannot extend it by
sending a partial record. Untimed low-level accepts still have no deadline.
The service adapter uses separate budgets for an idle listener poll and
a handshake. The latter uses the configured request timeout. The request
read receives its own budget after authentication. The scheduler remains
cooperative. A blocked native call can still require external intervention.

The continuous TLS service loops close and report a failed connection on
timeout, disconnect, or a recognized peer rejection. No handler runs on
these paths. The observable event is `tls_handshake_failed`. The fixed
reason omits peer certificates. An unexpected native handshake error, failed
socket registration or wait, invalid configuration or local cleanup error
propagates to the caller. A finite service call returns handshake errors
directly. Receive policy and client authentication apply to each new session.

A disconnected client may have caused an application write before the
response failed. The continuous loop records the response write failure
and drops that connection only when the native send reported a peer
disconnect and local release succeeded. The failed write adds no response
to the service count. Reconcile durable state before any client retry.

`TST-421-tls-worker-recovery` checks these paths with a private CA, required
client certificates, two queued connections during shutdown, a recorded
handler side effect and a failing allocation. The native TLS listener now
owns its transport separately from the configuration held by established
sessions. Rebuild the preview packages and runtime headers together.

## Subprocesses

Preview `std::process` uses `posix_spawn` with explicit standard streams.
The parent prepares arguments and environment before launch. Setting a
working directory, passing environment overrides and resolving a program
through the parent's PATH work together. Use an explicit absolute executable
for deterministic selection. Arguments with embedded NUL bytes are rejected.
Darwin uses close-on-exec by default for the spawn. Linux builds require the
glibc 2.34 close-from action. A missing descriptor boundary fails the launch.

For an empty input the child inherits a blocking, read-only pipe whose
writer has already closed. Nonempty input uses a private socket so that
the parent can send without changing process-wide signal handling.
EOF on both output streams does not prove the process exited. After all
streams close, the parent makes at most two short, timed rechecks before
waiting for an exit notification. The CLI monitors exit alongside captured
output for bounded or captured commands. Darwin uses a one-shot process
event and Linux uses a pidfd when available. Only a child status confirms
exit. The notification never reaps the child or authorizes group cleanup.

Registration is attempted once. If it races exit, lacks kernel support,
is interrupted, hits a descriptor or memory limit, or would occupy a closed
standard stream, the owner keeps its timed status checks. Other registration
errors fail the operation. Each poll in a bounded CLI command still waits
at most 20 ms between cancellation checks, subject to scheduling.

The parent alternates bounded reads and writes, retains the configured prefix
of each output, and keeps timing capture after the direct child exits. An
early stdin close cannot send SIGPIPE to the caller. A deadline with a live
child requests SIGKILL, closes pending input and allows up to two seconds
to observe termination and drain output. Descendants may read bytes already
buffered before timeout. Cleanup never sends them additional input. If a
writer outlives an exited child past the deadline, a wait fails or a drain
is incomplete, the operation reports an error. On failure the owner makes
a bounded cleanup attempt for a remaining direct child.
The caller must own its child statuses. Automatic SIGCHLD reaping is rejected.

Nested tools stay in the enclosing process group. The CLI or service
manager can therefore stop the group together. A standalone `std::process`
call controls only its direct child. Use the outer supervisor for tools
that start descendants. The API is synchronous and does not sandbox
untrusted programs. `nebula-runtime-process-tests` checks the actual
descriptor boundary, closed standard streams, early reader exit, continuous
output, a retained pipe and successful reuse after failure.

## Hosted worker failures

The [bounded run mode](tooling_cli.md#bounded-hosted-execution) contains
a single execution. It never restarts a command with unknown side effects.
The [service manager example](../docs/backend_operator_guide.md#example-systemd-layout)
separates the restart decision from worker memory and worker scheduling.

A region allocation that cannot fit the requested size and alignment
throws before changing a live block. Stream reads treat the requested size
as an upper bound and reserve at most 64 KiB per call. Callers must loop
for a full message. This bound does not limit the total number of readers
or the size of a complete application message.

An escaping `std::bad_alloc` reaches the hosted main boundary. The runtime
attempts a fixed diagnostic and calls `std::_Exit(71)`. No user exit
callback or buffered stream flush runs at this boundary. POSIX skips a
non-writable stderr and blocks SIGPIPE on the exiting thread. A readiness
sample cannot guarantee that a later write completes, especially with
competing writers, a stalled filesystem or synchronous Windows output.
Keep an external deadline. Request panic recovery does not allocate a
replacement HTTP response on this path.
A program can also return 71 explicitly. Kernel OOM kills, failed exception
unwinding and hard signals can bypass this boundary entirely.

The ordinary regression suite includes `TST-419-supervised-run` and
`TST-420-service-memory-pressure`. The latter injects an allocation
exception in a real HTTP handler. To test actual kernel pressure and
supervisor decisions, use a disposable Linux VM with a non-root user,
systemd 254 or later user manager, readable user journal, delegated cgroup v2 memory
and PID controllers and the normal Nebula build prerequisites. Run these
commands from the repository root with a fresh temporary directory.

```sh
export NEBULA_REPO_ROOT="$PWD" NEBULA_BINARY="$PWD/build/nebula"
case_dir="$PWD/tests/cases/test/TST-420-service-memory-pressure"
work="$(mktemp -d)"
cd "$work"
python3 -I -W error "$case_dir/verify.py"
python3 -I -W error "$case_dir/systemd_recovery.py" work/service-pressure/worker
```

The opt-in test creates transient user units with unique names, checks
their active limits, stalls and kills only its fixture, drives a capped
child into group OOM and checks the journal for the cause. It uses
shorter deadlines for stall detection and a 64 MiB memory ceiling for
the test units. The helper rechecks the unit limits and requests one 80 MiB
writable anonymous mapping with Linux `MAP_POPULATE`. Incremental page
faults can otherwise spend the observation window throttled at the 60 MiB
soft limit. The test still requires a real kernel OOM in the unit journal,
a single replacement and removal of the old helper. A successful mapping
or an allocation error alone does not meet those conditions.
After confirming that the worker has stopped, the test
queues one HTTP request and reads the response on that same TCP connection
after watchdog expiry, SIGKILL and a kernel OOM in separate trials. It
also tightens a disposable unit's memory maximum to remove the gap above
its high threshold. The next heartbeat must reject this change. A separate
service must answer requests during replacement, keep its PID and honor
an intentional stop. This test does not modify an installed service or run
in the default CI matrix.

For the internal mTLS variant, use the same VM prerequisites, OpenSSL
and a fresh working directory. The test creates temporary trust roots and
does not install certificates. Use the normal repository layout so the
tests can share their fixture.

```sh
export NEBULA_REPO_ROOT="$PWD" NEBULA_BINARY="$PWD/build/nebula"
case_dir="$PWD/tests/cases/test/TST-421-tls-worker-recovery"
work="$(mktemp -d)"
cd "$work"
python3 -I -W error "$case_dir/verify.py"
python3 -I -W error "$case_dir/systemd_tls.py" work/tls-worker/worker
```

The manager keeps the listening TCP socket only. The test queues one
ClientHello before worker loss, completes the handshake on the same
connection after replacement and rechecks client authentication. It also
withholds the replacement's CA file during a crash. The unit must exhaust
its start budget, release the socket and leave the independent service
running. The manager, kernel, trust files and host remain shared dependencies.

## Release-control-plane host and data recovery

The [optional writer profile](../examples/release_control_plane_workspace/deploy/operations/writer_fence.md)
uses a single PostgreSQL authority. Unconfirmed authority rejects requests with 503
except for liveness. A new appointment requires operator approval and independent
supervisor progress. A stale or stopped observer cannot prolong an expired appointment.
An in-flight database transaction can outlive its lease. Promotion must serialize
with that transaction. External effects require separate reconciliation.

Run the private PostgreSQL gate against a disposable socket-only cluster.

```sh
python3 -W error scripts/test_postgres_contracts.py --binary build/nebula --pg-bin "$(pg_config --bindir)"
python3 -W error tests/run.py --suite test --filter 'TST-440-*' --binary build/nebula --fail-on-skip
```

The database gate checks distinct login roles, repeat and stale observations, live
handover denial, an open transaction spanning expiry, trigger loss, offline and
restarted authority, and logical restore with fresh identities. TST-440 exercises
a pinned SQLite image while committed changes remain in the WAL. It rejects damage,
mixed sidecars and existing destinations and checks authorization after restart.

For an isolated two-host drill, use the sample systemd unit on one worker and
the separate observer identity. Disconnect the observer from the manager while
the worker remains alive. Verify expiry at the primary, continued liveness,
denied writes and rejection of late renewal. Nominate the next worker, compare
revision history, commit once and retry on the stale host. Preserve evidence of
each denial and the final commit. These operator checks require separate hosts
and are outside the single-cluster automated gate.
