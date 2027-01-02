# Support Matrix

Compiler/tooling GA release assets:

- macOS x86_64
- macOS arm64
- Linux x86_64
- Windows x86_64

Primary 1.0 authoring target:

- small-to-medium CLI / system tools
- file-oriented utilities using bundled `std`, including `std::fs`
- process-oriented internal tooling using preview [`std::process`](../spec/fault_containment.md#subprocesses)
  on macOS and Linux with glibc 2.34 or later, with argv execution, descriptor isolation,
  timeout and capped output. Windows process parity is not claimed.

Installed GA surface:

- compiler / CLI
- bundled `std`
- runtime headers
- release documentation
- optional Linux backend SDK (`nebula-service`, `nebula-observe`, backend docs/examples) when explicitly installed

The installed component profile is documented in `docs/toolchain_profile.md`: Nebula ships the
compiler/CLI, bundled standard-library sources, runtime headers, hosted-registry helpers, and docs,
while host C++ compilers, `git`, Python registry helpers, and CMake source-build tooling remain
external prerequisites.

Backend service GA target:

- Production services: Linux x86_64
- Development and local smoke: macOS x86_64/arm64, Linux x86_64

Installed Linux backend SDK package matrix:

- `nebula-service`: Linux backend GA service core; current profile targets Linux x86_64 in production and macOS/Linux for local development, with env-driven service config, request-id header policy, request context, JSON framework errors, and drain/shutdown-file based graceful quiesce
- `nebula-observe`: Linux backend GA observability helper; same host reach as `nebula-service` for log/counter events, including request-correlated error logs
- installation contract: shipped as a separate Linux backend SDK asset and installed only on explicit opt-in

Installed Linux backend SDK preview package matrix:

- `nebula-auth`: Linux x86_64 installed preview package for backend-first internal apps when the
  backend SDK asset is installed; still documented as preview rather than backend SDK GA, with
  RS256 JWT verification against caller-provided JWKS text and no local accounts, browser login
  flow, JWKS URL fetch/cache, or session platform claim.
- `nebula-config`: Linux x86_64 installed preview package for backend-first internal apps when the
  backend SDK asset is installed; still documented as preview rather than backend SDK GA, with
  typed env parsing, mounted-secret file reads, mutual-exclusion checks, and redacted diagnostics.
- `nebula-db-sqlite`: Linux x86_64 installed preview package for backend-first internal apps when
  the backend SDK asset is installed; still documented as preview rather than backend SDK GA, with
  runtime-backed SQLite connection / transaction / result-set handles, migration runner, narrow
  query/execute helpers, and row getters
- `nebula-jobs`: Linux x86_64 installed preview package for backend-first internal apps when the
  backend SDK asset is installed; still documented as preview rather than backend SDK GA, with DAG
  validation, SQLite-first run storage, worker leases, retry/dead-letter, idempotent event receipt,
  and durable outbox helpers

Repo-local preview package matrix:

- `nebula-db-sqlite`: macOS + Linux; current preview embedded-data slice for backend-first internal
  apps, additionally shipped as an installed preview package inside the Linux backend SDK asset on
  Linux x86_64, including runtime-backed SQLite connection / transaction / result-set handles,
  migration runner, narrow query/execute helpers, and row getters
- `nebula-db-postgres`: macOS + Linux hosts with PostgreSQL client libraries available at runtime;
  current preview network-data slice for backend-first internal apps, including dynamic `libpq`
  probing, runtime-backed PostgreSQL connection / result-set handles, migration runner, narrow
  query/execute helpers, and row getters; repo-local path dependency only in this wave. The release
  control-plane forcing app may opt into it with `APP_DATA_BACKEND=postgres`, while SQLite remains
  the default data plane.
  This example has an optional [PostgreSQL writer fence](../examples/release_control_plane_workspace/deploy/operations/writer_fence.md)
  using a Linux systemd observer and a single primary. Its [SQLite checkpoint tool](../examples/release_control_plane_workspace/deploy/operations/README.md#sqlite-backup)
  targets macOS and Linux. Both are repository-local operator previews. Automatic
  cross-database failover and recovery of accepted sessions remain unsupported.
- `nebula-auth`: macOS + Linux; current preview resource-server authentication slice for
  backend-first internal apps, with RS256 JWT verification against caller-provided JWKS text and no
  local accounts, browser login flow, JWKS URL fetch/cache, or session platform claim. It is
  additionally shipped as an installed preview package inside the Linux backend SDK asset on Linux
  x86_64.
- `nebula-config`: macOS + Linux; current preview app-level env and mounted-secret helper for
  backend-first internal apps, with typed env parsing and redacted diagnostics. It is additionally
  shipped as an installed preview package inside the Linux backend SDK asset on Linux x86_64 and
  does not claim cloud KMS, dynamic rotation, or secret storage.
- `nebula-jobs`: macOS + Linux; current preview jobs/workflow kernel with DAG stage validation,
  SQLite-first run storage, pull-based worker leases, retry/dead-letter, idempotent event receipt,
  and durable outbox helpers. It is additionally shipped as an installed preview package inside the
  Linux backend SDK asset on Linux x86_64 and does not claim Postgres jobs storage, native broker
  clients, cron daemon ownership, workflow UI, in-process shell execution, or distributed agents.
- `nebula-crypto`: macOS + Linux
- `nebula-tls`: macOS + Linux; preview outbound/client TLS with TLS 1.2 / TLS 1.3 policy,
  explicit client identity attach for mTLS, explicit ALPN policy shape, and a narrow preview
  HTTP/2 client path
- `nebula-tls-server`: macOS + Linux; preview inbound TLS listener/server stream package for
  internal east-west service hops, plus the thin `service::tls` integration seam and narrow
  preview HTTP/2 service-to-service path. Optional listener recovery for
  the draining TLS service requires Linux, systemd 254+ and cgroup v2.
  See the [operator guide](backend_operator_guide.md#listener-recovery).
- `nebula-pqc-protocols`: same host reach as `nebula-crypto`; current preview includes signed
  payload helpers, ciphertext-only KEM envelopes, and `pqc::channel` with pinned signed initiator
  acceptance for server-side mutual-auth experiments
- `nebula-qkd`: same host reach as `nebula-crypto`; preview QKD KME/KMS key-delivery integration
  package with ETSI GS QKD 014 v1.1.1-style request/response helpers and a deterministic mock provider
- `nebula-qcomm-sim`: same host reach as `nebula-crypto`; experimental BB84 simulation-only preview
- `nebula-thin-host-bridge`: compiler/tooling hosts; preview command/event/snapshot envelope
  contract for thin-host app cores, including `correlation_id`, `state_revision`, deterministic
  replay, and rejection semantics; no renderer, widget, layout, style, accessibility, packaging, or
  native UI platform contract
- `nebula-ui`: compiler/tooling hosts; preview semantic UI tree package paired with `ui` / `view`
  syntax, `nebula-ui.tree.v1` validation, JSON IR, a headless adapter, guarded native smoke
  assets, preview lifecycle/accessibility summaries, and thin-host packaging/update fixtures,
  without a mature native renderer or app-store distribution contract

Repo-local preview example matrix:

- `examples/pqc_secure_service`: development/smoke on macOS + Linux from a repo checkout; illustrative application-layer PQC flow, not an installed GA service surface
- `examples/qcomm_bb84_lab`: development/smoke on macOS + Linux from a repo checkout; simulation-only lab example
- `examples/thin_host_app_core`: development/smoke on compiler/tooling hosts from a repo checkout; thin-host architecture sample, not a native UI platform contract
- `examples/thin_host_bridge_contract`: development/smoke on compiler/tooling hosts from a repo
  checkout; focused v1 envelope and negative-path smoke for `official/nebula-thin-host-bridge`

The [direct x86-64 emitter](../spec/native_object.md) is an experimental scalar
object path. [BLD-034](../tests/cases/build/BLD-034-native-object/verify.py)
covers its object contract. `UOS-BE-002` still requires production qualification,
tool provenance and reproducible bootstrap evidence.

The [WebAssembly emitter](../spec/wasm.md) is experimental. Its scalar output
does not change the supported native backend or the UniverseOS gates.
The bundled `std::text` queries work on hosted strings. Using them across a
[threaded join](../spec/scoped_borrows.md) remains experimental.

UniverseOS gate support posture:

No UniverseOS gate is accepted in this support matrix. Planned and experimental gates are release
documentation and contract-test evidence only; they do not create a supported OS/runtime surface.

| Gate | Registry status | Support posture |
| --- | --- | --- |
| `UOS-DOC-001` | `experimental` | contract evidence only; documents staged claim boundaries |
| `UOS-CLI-001` | `experimental` | contract evidence only; rejects hosted `std` imports under system/no-std gates |
| `UOS-CLI-002` | `experimental` | contract evidence only; enforces strict-region diagnostics under system/no-std gates |
| `UOS-LANG-001` | `planned` | future-only, not supported; low-level move/lifetime/alias/concurrency soundness is not yet specified and proved |
| `UOS-ABI-001` | `experimental` | contract evidence only; hosted C++23 ABI/layout goldens, not system ABI support |
| `UOS-ABI-002` | `planned` | future-only, not supported; no freestanding system ABI or compatibility contract |
| `UOS-CORE-001` | `experimental` | contract evidence only; no-std smoke and library-layer docs, not a no-std runtime |
| `UOS-CORE-002` | `planned` | future-only, not supported; no freestanding core library, startup, panic, allocation-hook, or target runtime |
| `UOS-BE-001` | `experimental` | contract evidence only; C++23 backend boundary, not backend independence |
| `UOS-BE-002` | `planned` | future-only, not supported; no direct production backend or reproducible independent compiler bootstrap |
| `UOS-BOOT-001` | `planned` | future-only, not supported; a strict Limine v12.12.0 protocol/ABI candidate is pinned, but complete clang/ld.lld/boot/image-tool provenance and compatibility evidence are still missing |
| `UOS-BOOT-002` | `experimental` | contract evidence only for macOS/Linux-host `Int/Bool/Void` ELF objects with scalar exports, byte I/O, word operations and a user gate |
| `UOS-BOOT-003` | `planned` | future-only, not supported; opt-in fixed ELF experiment with a C adapter, general ABI and runtime pending |
| `UOS-BOOT-004` | `planned` | future-only, not supported; opt-in BIOS ISO experiment pending toolchain qualification |
| `UOS-BOOT-005` | `planned` | future-only, not supported. [Opt-in isolation and serial experiment](universeos/qemu_boot_hello.md) for one instrumented QEMU machine |

Important caveat:

- Windows remains part of the compiler/tooling release contract, not the full service-package maturity contract.
- fresh-install and installed-binary smoke for the GA surface are centered on the CLI/tooling story, including `nebula new --template cli` and `nebula run ... -- <program-args...>`
- The default binary archives and install scripts do not install the backend SDK; Linux users must opt in to the backend SDK asset when they want installed backend packages.
- Remaining preview packages under `official/*` are still consumed from a source checkout via `path` dependencies.
- `nebula-qkd` is real QKD key-delivery integration code at the SAE/KME software boundary, but it is
  still preview and does not claim QKD hardware support, trusted-node networking, security
  certification, or QKD-TLS GA. Its built-in live transport is limited to cleartext local/dev HTTP
  lab KME tests and a narrow outbound mTLS adapter preview; production KME access still requires
  deployment-owned certificate lifecycle, vendor adapter policy, and security validation.
- the first internal-app platform wave remains backend-first: embedded data through
  `nebula-db-sqlite` preview comes before any claim of a mature UI/native app platform
- Native UI / desktop platform work is still post-1.0 preview scope. `nebula-ui` establishes a
  semantic UI IR plus headless/native adapter contract smoke. The new lifecycle/accessibility and
  packaging/update fixtures are preview contracts, not a complete SwiftUI/Qt/Flutter-class UI
  platform.
- the intended frontend/native direction is still the thin-host split documented in
  `docs/thin_host_app_shell.md`, not a pure-Nebula UI framework story
- the lane-by-lane maturity/gap contract for broader APP-platform claims lives in
  `docs/app_platform_convergence.md`
- universeOS and low-level system-profile claims are not part of the current support matrix; the
  staged convergence and future no-std/freestanding gates live in `docs/universeos_convergence.md`
  and `docs/system_profile.md`
- experimental system-profile CLI gates are available for contract checking:
  `--target system|freestanding|<triple>`, `--profile system`, `--no-std`, and
  `--panic abort|trap`; they forbid bundled `std` imports and force strict-region
  diagnostics, but they do not yet provide a freestanding runtime or kernel/driver support
- an additional exact experimental build request, `--emit freestanding-object --target
  x86_64-unknown-none --panic trap --freestanding-toolchain-root <absolute-clang-root>`, emits a
  primitive-only audited ELF relocatable object; it does
  not accept the broad target aliases above, does not link or boot, and does not create a supported
  system-profile/runtime surface
- that experimental publication path is currently available only on macOS/Linux hosts; Windows
  remains supported for the compiler/tooling GA surface and fails this exact request explicitly
  with `NBL-CLI-FS-HOST-UNSUPPORTED`
- `nebula-qcomm-sim` is experimental preview only and is not a security or hardware-support contract.
