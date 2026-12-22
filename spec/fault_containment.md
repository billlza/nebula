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
   A timed accept checks the listener between bounded sleeps.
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
  listener with two pending accepts, checks an established transfer and
  aborts a pending read. The official TLS package tests run on macOS and Linux.
- For new shared services, test an operation in flight, concurrent unrelated
  work, repeated shutdown, failure of the recovery path and subsequent
  progress. Record which failure was injected and which was observed directly.

This socket contract applies to sockets owned by one cooperative scheduler. It does
not add cross-thread socket ownership, preemption, cancellation of a blocking
system resolver, or recovery from process abort, allocator exhaustion,
corrupted memory or kernel failure. Independent protection against a process
failure requires a separate fault boundary outside that process.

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
attempts a fixed diagnostic and exits with status 71. Request panic
recovery does not allocate a replacement HTTP response on this path.
A program can also return 71 explicitly. Kernel OOM kills, failed exception
unwinding and hard signals can bypass this boundary entirely.

The ordinary regression suite includes `TST-419-supervised-run` and
`TST-420-service-memory-pressure`. The latter injects an allocation
exception in a real HTTP handler. To test actual kernel pressure and
supervisor decisions, use a disposable Linux VM with a non-root user,
systemd user manager, readable user journal, delegated cgroup v2 memory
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
the test units. A separate service must answer requests while the failed
worker is replaced, keep its PID and honor an intentional stop. This test
does not modify an installed service or run in the default CI matrix.
