# App Platform Convergence Matrix

This directory fixes Nebula's broader APP-platform comparison story to one narrow, honest lane:

- backend-first internal applications first
- thin-host UI contracts second
- broader pure-Nebula app-platform claims only after those two lanes are real

Unlike `benchmarks/backend_crypto`, this matrix does not claim a hard-win story today. It defines
the fixed workloads and reference stacks that future APP-platform maturity claims must answer.

## Fixed Workloads

- `cli_cold_start`
  - operator/dev CLI startup on a representative real workspace CLI
- `service_json_db_crud`
  - long-lived service plus JSON plus embedded-data CRUD path
- `thin_host_bridge_roundtrip`
  - host<->core command/query/event bridge round-trip path
- `thin_host_payload_command_roundtrip`
  - JSON payload command decode, indexed payload traversal, direct-state reduce, and snapshot path
- `state_sync_latency`
  - typed internal command/state transition plus terminal snapshot/update propagation path
- `resident_memory`
  - steady-state memory footprint for a representative long-lived internal app service
- `nebula_ui_startup`
  - Nebula UI semantic tree construction startup path
- `ui_action_roundtrip`
  - typed action-index extraction and validation without JSON wire reparse
- `ui_snapshot_render`
  - typed view-model to stable `nebula-ui.tree.v1` JSON handoff path
- `ui_layout_pass`
  - deterministic Nebula-owned layout derivation for the UI IR
- `ui_render_list_build`
  - display-list/render-command generation from layout output
- `ui_hit_test_dispatch`
  - layout hit-test to stable action id resolution
- `ui_patch_apply`
  - classify a typed model change before materializing a JSON patch. Only the first
    input value may change in a property patch. Both implementations require a full
    replacement when another field changes, including simultaneous edits. Results
    from the earlier C++ input-first shortcut are a separate baseline.
- `ui_gpu_submit_smoke`
  - null GPU submit smoke over render-list command metadata

## Reference Stacks

- `C++`
  - `clang/cmake + asio/beast + sqlite + Qt`
- `Rust`
  - `cargo + tokio/axum + serde + rusqlite/sqlx + tauri/egui`
- `Swift`
  - `SwiftPM + SwiftNIO/Vapor + Foundation + SQLite wrapper + SwiftUI/AppKit/UIKit`

## Responsibility Split

Measurements stay partitioned into:

- `Nebula-owned`
- `Host-owned`
- `Ops-owned`

This prevents host-renderer costs or packaging-system costs from being misreported as if they were
pure Nebula runtime behavior.

## Current Repo State

- the workload manifest is fixed in `matrix.json`
- the current planning/validation helper is `scripts/app_platform_bench.py`
- C++ reference workloads now exist for the first Nebula-owned backend, thin-host, and UI IR hot
  paths:
  - `service_json_db_crud`
  - `thin_host_bridge_roundtrip`
  - `thin_host_payload_command_roundtrip`
  - `state_sync_latency`
  - `ui_action_roundtrip`
  - `ui_snapshot_render`
  - `ui_layout_pass`
  - `ui_render_list_build`
  - `ui_hit_test_dispatch`
  - `ui_patch_apply`
  - `ui_gpu_submit_smoke`
- Nebula-backed runnable workloads now exist for:
  - `cli_cold_start`
  - `service_json_db_crud`
  - `thin_host_bridge_roundtrip`
  - `thin_host_payload_command_roundtrip`
  - `state_sync_latency`
  - `resident_memory`
  - `nebula_ui_startup`
  - `ui_action_roundtrip`
  - `ui_snapshot_render`
  - `ui_layout_pass`
  - `ui_render_list_build`
  - `ui_hit_test_dispatch`
  - `ui_patch_apply`
  - `ui_gpu_submit_smoke`
- the extracted thin-host bridge is now consumed by:
  - `official/nebula-thin-host-bridge`
  - `examples/thin_host_app_core`
  - `examples/thin_host_bridge_replay`
  - `examples/thin_host_bridge_contract`
- the representative Nebula paths are fixed to the existing repo samples
- For `cli_cold_start`, `metrics` times argument parsing, validation and rendering inside the
  benchmark process. `process_startup` measures 21 separate invocations of the release
  `ctl` executable with the same arguments. It includes process creation, output collection and
  exit. Compilation and output verification are outside the timer. Each launch must exit
  successfully with the exact normalized URL in JSON and empty stderr. The first sample is
  included and reported separately. File-system caches are uncontrolled. The result retains
  all elapsed times in nanoseconds and reports the nearest sampled percentiles in milliseconds.
- `run-nebula` writes the result payload even when a workload fails and returns a nonzero
  exit status if any workload failed.
- `compare` requires nonempty result arrays with unique workload names. Duplicate JSON keys,
  malformed rows and conflicting exit codes cause an input error before a report is written.
  For matched successful workloads it checks the same counts, labels and timing metrics as
  the runners. Invalid measurements or ratios produce `invalid_metrics` with no ratios.
  Failed workloads and missing references remain visible in the report. Any such row makes
  the comparison exit with status 1. Reference-only workloads are excluded from the comparison.
- this wave now includes real Nebula workload execution for the current CLI, service, thin-host,
  and ops-memory lanes, while the broader cross-language matrix still remains a staged plan rather
  than a filled diff table
- the C++ reference lane is measurement-only and currently covers a SQLite-backed backend CRUD
  baseline plus single-file STL app-core/UI IR baselines, not Qt/asio/beast/renderer parity
- the backend CRUD C++ reference uses SQLite `FULLMUTEX` so the comparison keeps the same
  thread-safety posture as Nebula's default SQLite data plane
- both CRUD runners allocate a private temporary directory per process. They close and
  remove the on-disk database after each iteration. A setup or cleanup error fails the run.
  The SQLite settings are implementation-specific: Nebula requests WAL and NORMAL, while
  the reference uses the linked SQLite library's default journal and sync settings.
- thin-host timed workloads validate canonical event/snapshot wire text in the timed loop, matching
  the C++ reference lane; broader malformed/schema-mismatch parsing remains covered by bridge
  contract tests rather than repeated inside the microbenchmark
- `thin_host_payload_command_roundtrip` isolates command payload costs from the older no-payload
  bridge path: JSON remains the wire contract, but payload field access is expected to use indexed
  traversal once the envelope has been validated.

## Useful Commands

```bash
python3 scripts/app_platform_bench.py verify
python3 scripts/app_platform_bench.py plan --format json
python3 scripts/app_platform_bench.py plan
python3 scripts/app_platform_bench.py run-nebula --binary ./build/nebula --workload thin_host_bridge_roundtrip --workload thin_host_payload_command_roundtrip --workload state_sync_latency --json-out artifacts/app-platform-nebula.json
python3 scripts/app_platform_bench.py run-reference --stack cpp --workload service_json_db_crud --workload thin_host_bridge_roundtrip --workload thin_host_payload_command_roundtrip --workload state_sync_latency --workload ui_action_roundtrip --workload ui_snapshot_render --workload ui_layout_pass --workload ui_render_list_build --workload ui_hit_test_dispatch --workload ui_patch_apply --workload ui_gpu_submit_smoke --json-out artifacts/app-platform-cpp.json
python3 scripts/app_platform_bench.py compare --stack cpp --nebula-json artifacts/app-platform-nebula.json --reference-json artifacts/app-platform-cpp.json
```
