# Current Execution Plan

The active work is the Nebula language and the staged UniverseOS kernel. This plan sets
engineering priorities. The [support matrix](support_matrix.md), [system profile](system_profile.md)
and [UniverseOS gates](universeos/gates.md) define the current support boundaries.

## Current priorities

Follow the [convergence plan](universeos_convergence.md). Keep compiler correctness and
failure reporting ahead of performance claims. Validate each kernel milestone with Nebula
programs, an independent caller or trace, and a failure case that exercises cleanup.

### Compiler and test reliability

Keep focused tests and the full contract suite reliable.

#### Required behavior

- no warning-suppression fixes
- no timeout-padding as a bug mask
- no benchmark threshold loosening to manufacture a win
- contract drift must be documented and tested

#### Primary gates

- strict build
- focused contract tests for touched modules
- keep hosted `build`/build-enabled `run` publication, dependency identity, signal cancellation,
  and private execution leases fail-closed. Apply the same lifecycle to `test`, `bench`,
  linker-selected inputs, crash recovery and cross-platform namespace and ACL behavior
- `python3 scripts/app_platform_bench.py verify`
- full contract suite before release-facing claims

The [WebAssembly path](../spec/wasm.md) is a bounded experiment in direct
code generation. Keep the engine execution checks and the standard hosted
path independent. The [parallel text example](../examples/parallel_text/README.md)
exercises scoped shared reads and installed standard library queries.

### Nebula bare-metal ABI and UniverseOS kernel

Advance Nebula's freestanding language subset and the UniverseOS boot path in independently
verifiable steps.

#### Current evidence

- `UOS-BOOT-002` has an experimental primitive-only ELF object slice for the exact
  `x86_64-unknown-none`/trap request.
- `UOS-BOOT-001` now has a strict Limine v12.12.0 protocol/ABI candidate. It remains planned because
  compiler/linker/boot/image-tool provenance and compatibility are incomplete.
- [The x86-64 experiment](universeos/qemu_boot_hello.md) links kernel and user objects
  with a Limine adapter. Its [single-CPU workload](universeos/x86_64_guest.md)
  checks physical allocation failure and recovery, independent page tables,
  ring transitions, syscalls, timer preemption and teardown. It compares the serial
  result with a CPU trace. Full promotion of `UOS-BOOT-003` through `UOS-BOOT-005`
  remains contingent on ABI, runtime, toolchain and cross-host evidence.
- Readiness is tracked by the non-additive evidence ledger in
  `docs/universeos/readiness_assessment.md`; product-completion percentages are intentionally not
  used.

#### Regression checks

- [BLD-034](../tests/cases/build/BLD-034-native-object/verify.py) compiles the scheduler
  and user task with the [direct x86-64 emitter](../spec/native_object.md). The Linux
  x86-64 checks exercise the scheduler, scalar calls and arithmetic traps.
- [BLD-033](../tests/cases/build/BLD-033-freestanding-scalar-abi/verify.py) checks the
  freestanding ABI. On x86-64 Linux, a C caller exercises the exported Nebula scheduler
  over every ready mask and starting cursor for the nine-slot guest.
- [TST-426](../tests/cases/test/TST-426-universeos-memory/memory.c) checks physical frame
  ownership, zeroing and private page tables. [TST-427](../tests/cases/test/TST-427-universeos-dispatch/dispatch.c)
  covers partial allocation rollback, scheduling decisions, syscall limits and reaping.
- The [boot experiment](universeos/qemu_boot_hello.md) checks the actual privilege transitions
  and timer on one virtual CPU. Host tests alone cannot establish those properties.

Further qualification requires evidence for the following work.

- explicit system-profile rules for allocation, panic, ABI, unsafe code and hosted-std rejection
- a freestanding runtime beyond the current scalar subset
- multiple guest program images, independent restart and persistent recovery
- equivalence checks, debug information and optimized output for the native emitter
- a reproducible compiler bootstrap plan. The current C++ boundary still depends on host tools.

### Default execution latency

Measure end-to-end CLI P99 and the inner `std::process` call separately. Keep build-enabled
runs, unbounded launches and bounded `--no-build` launches separate. Report first creation,
repeated launches, contention, failures and timeouts. Compare the same program and host
conditions against a fixed revision. Preserve the executable identity and cleanup checks
in [TST-428](../tests/cases/test/TST-428-default-execution/verify.py) and the
[launch contract](../spec/tooling_cli.md#experimental-bounded-macos-run-cache).

## Hosted compatibility backlog

The following workstreams provide existing examples and regression coverage. Their product
features are outside the active language and kernel milestones. Keep their contracts working
when changing shared compiler and runtime code. Hosted examples do not qualify a kernel gate.

### Thin-host media player example

Use `examples/thin_host_media_player` as an integration fixture for the existing boundary
between Nebula code and native adapters.

Nebula owns:

- media library state
- playback settings
- import/download commands
- command validation
- events and snapshots
- SQLite receipts
- startup recovery diagnostics
- jobs/outbox markers
- bundle/update manifest validation
- observe markers

Host/native sidecars own only:

- file picker and platform I/O
- codec/player engine integration
- torrent engine integration
- native dependency probes
- host rendering shell

Exit criteria:

- the app can launch on macOS and Linux with clear native dependency diagnostics
- local media import/open/play/pause/seek works through Nebula commands/events/snapshots
- torrent flow is loopback/local-testable or explicitly gated with diagnostics
- crash/recovery facts are persisted and explainable from receipts
- Nebula-first boundary tests prove native code does not own app business state

### App-Local Runtime Substrate

Goal:

- Make standalone/thin-host apps get a reusable local runtime baseline without making the substrate
  media-player-specific or game-specific.

Scope:

- SQLite default local receipts
- recovery replay trace API
- startup recovery policy summaries
- lifecycle markers such as `startup_started`, `app_ready`, `app_degraded`, `shutdown_clean`
- first usable snapshot readiness evidence
- config/auth/jobs/observe composition
- PostgreSQL remains preview opt-in, not default app-local state

Exit criteria:

- app runtime can explain the previous session state after startup
- receipt schema is stable enough for replay/recovery smokes
- update/recovery markers are tied to bundle/update manifests
- no app-domain assumptions leak into generic substrate APIs

### Bridge, State Sync, And JSON Wire Performance

Goal:

- Keep pushing the hot paths closest to C++ parity or local wins without compromising semantics.

Priority hot paths:

- `thin_host_payload_command_roundtrip`
- `ui_action_roundtrip`
- `ui_snapshot_render`
- `state_sync_latency`
- JSON wire indexed traversal
- Result access helpers and direct-state preview lanes
- struct-copy/codegen constant-folding costs
- HTTP route/json/bytes/SQLite backend workloads

Rules:

- every parity claim needs same-machine C++ reference JSON
- preserve external JSON wire contracts even when internal paths use typed/indexed models
- direct-state lanes must be explicitly marked preview and only accept already-validated inputs

### Backend Platform Closure

Goal:

- Continue turning backend-first app pieces into repeatable platform assets.

Near-term modules:

- `official/nebula-config` hardening
- `official/nebula-auth` resource-server boundaries
- `official/nebula-db-sqlite` performance and recovery semantics
- `official/nebula-db-postgres` preview contract hardening
- `official/nebula-jobs` installed-preview lifecycle
- `official/nebula-observe` app/runtime evidence integration
- Keep internal TLS recovery gated by TST-418, TST-421 and the
  [systemd fault exercise](../spec/fault_containment.md#hosted-worker-failures).
  Cross-host failover and recovery of accepted sessions remain outside this preview.
- Exercise the release-control-plane [writer handover](../examples/release_control_plane_workspace/deploy/operations/writer_fence.md)
  in the private PostgreSQL gate and keep SQLite restore covered by TST-440.
  Independent physical hosts, database failover and external effect reconciliation
  still require deployment-specific evidence.

Exit criteria:

- release-control-plane and at least one real app consume the reusable packages
- SQLite remains the default durable local data plane
- Postgres is opt-in preview with explicit diagnostics and no hidden fallback
- deploy, upgrade, backup, restore, recovery, logs, and metrics are documented for production-like
  internal apps

### GUI Preview Without Overclaiming

Goal:

- Build Nebula-owned UI semantics while keeping mature rendering/windowing claims behind evidence.

Allowed now:

- typed UI model
- `nebula-ui.tree.v1` validation
- non-JSON internal layout model
- render-list/display-list preview
- action/hit-test index caches
- patch/diff previews
- guarded native adapter smoke
- thin-host host shell and bundle/update previews

Not claimed yet:

- complete native renderer
- complete accessibility stack
- App Store/notarization/update GA
- SwiftUI/Qt/Flutter-class widget toolkit
- full pure-Nebula GUI platform

### Crypto, PQC, And QKD Differentiation

Goal:

- Keep quantum-communication differentiation real and bounded.

Allowed now:

- PQC application-layer protocol helpers
- QKD KME/KMS key-delivery provider contract
- deterministic mock providers
- mTLS adapter preview for production-shaped QKD access
- negative-path tests and explicit error semantics

Not claimed yet:

- security certification
- physical QKD hardware implementation
- trusted-node network ownership
- QKD-TLS GA
- broad PKI lifecycle platform

## Module Entry Template

Every new module should state:

- objective
- source surface: GA, installed-preview, repo-preview, or experimental
- non-goals
- user-visible behavior
- failure semantics
- focused tests
- performance gates if relevant
- docs to update
- release impact

## Module Exit Template

A module is not done until:

- code compiles warning-free in the relevant gate
- focused tests pass
- docs match the new boundary
- benchmarks are updated when performance was part of the claim
- full suite is either green or explicitly deferred with a concrete reason
- unrelated worktree drift is excluded from commit
