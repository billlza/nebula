# Nebula Maturity Compared with C++, Rust, and Swift

Reference date: 2026-09-05.

This is an evidence-oriented comparison, not a delivery percentage or schedule. A repository-local
prototype and a supported language ecosystem are different kinds of evidence, so the ordinal values
below must not be added or averaged. The current working tree still requires clean, exact-commit,
cross-platform validation before any row can support a release claim.

The live canonical assessor scores independent capability domains, not the broad comparison themes
used in this document. At the bound current-worktree snapshot, 149 of 151 domains score 0, only
`capability-pipeline-frontend` and `capability-release-sbom` score 1, and no domain scores 2 or
higher. The table below therefore names those signals instead of inventing a row-level aggregate.

## Reference Baselines

- C++ is benchmarked against the published ISO/IEC 14882:2024 standard (commonly called C++23),
  established multi-vendor compilers and debuggers, platform ABIs, and its long-lived library
  ecosystem. C++26 remains work in progress at the reference date.
- Rust is benchmarked against stable Rust 1.98.1, the 2024 edition compatibility model, the Rust
  Reference, Cargo, tiered platform support, and the standard `core`/`alloc`/`std` split.
- Swift is benchmarked against stable Swift 6.3.x, Swift language modes and concurrency checking,
  Swift Package Manager, SourceKit-LSP/LLDB, supported Apple/Linux/Windows/Android targets, and the
  current experimental Embedded Swift boundary.

Official reference material:

- [ISO/IEC 14882:2024](https://www.iso.org/standard/83626.html) and
  [WG21 current status](https://isocpp.org/std/status)
- [Rust 1.98.1 release notes](https://doc.rust-lang.org/releases.html),
  [Rust Reference](https://doc.rust-lang.org/stable/reference/), and
  [Rust editions](https://doc.rust-lang.org/edition-guide/editions/)
- [Swift 6.3 release](https://www.swift.org/blog/swift-6.3-released/),
  [Swift concurrency](https://docs.swift.org/swift-book/LanguageGuide/Concurrency.html), and
  [Swift platform support](https://www.swift.org/platform-support/)

## Evidence Scale

| Level | Meaning |
| ---: | --- |
| 0 | No direct implementation evidence. |
| 1 | Narrow prototype with explicit exclusions. |
| 2 | Repeatable repository-local implementation across meaningful cases. |
| 3 | Release candidate with stable contract, migration policy, and supported-host evidence. |
| 4 | Supported production capability with compatibility and operational evidence. |
| 5 | Mature independent ecosystem with broad adoption and sustained compatibility evidence. |

## Current Distance by Capability

| Capability | Canonical evidence status | Mature-language benchmark | What is still missing |
| --- | --- | --- | --- |
| Core syntax, control flow, algebraic data, and generics | Pipeline frontend is an adjacent score-1 signal; broader language-semantic domains remain at score 0, and no coarse aggregate is defined. | All three have broad, specified language surfaces and years of compatibility experience. | Trait/protocol bounds, closures, richer collections and iterators, complete constant evaluation, stable language-version rules, and adversarial semantic tests. |
| Ownership, aliasing, and memory safety | No directly corresponding score-1 domain; canonical evidence remains at score 0. | Rust has explicit ownership/borrowing and auditable `unsafe`; Swift has initialization, bounds, ARC/value semantics, and increasingly explicit ownership; C++ supplies the low-level object-model and lifetime problems that the contract must address. | Normative move, lifetime, alias, provenance, initialization, destruction, unsafe, FFI, and data-race semantics plus soundness tests. Region inference alone is not a memory-safety proof. |
| Concurrency | No directly corresponding score-1 domain; canonical evidence remains at score 0. | C++ has threads, atomics, and a standardized memory model; Rust connects ownership to `Send`/`Sync`; Swift 6 language mode checks isolation and many data races. | A language memory model, atomics, cancellation, structured concurrency, cross-thread ownership, scheduler contracts, and race/deadlock testing. The current cooperative async runtime is not equivalent. |
| Backend and bootstrap independence | No directly corresponding score-1 domain; canonical evidence remains at score 0. | Mature toolchains emit native/object formats across many targets; Rust and Swift ship maintained LLVM-based toolchains, while C++ has multiple independent implementations. | A supported direct backend or reproducible stage-0/stage-1 bootstrap, complete linker/runtime input closure, optimization/debug-info support, and cross-host rebuild equivalence. C++23 emission through external clang is not independence. |
| ABI and interoperability | No directly corresponding score-1 domain; canonical evidence remains at score 0. | C++ relies on established platform ABIs; Rust exposes explicit C representations while not promising a stable native Rust ABI; Swift maintains language/ABI compatibility policies and expanding C/C++ interop. | A versioned freestanding ABI, target layouts, calling conventions, aggregate/error representations, symbol/version policy, and cross-language fixtures. The current scalar C ABI is deliberately narrow. |
| Standard library | No directly corresponding score-1 domain; canonical evidence remains at score 0. | C++ ships a large standardized library; Rust has `core`, `alloc`, and `std`; Swift has a production standard library and cross-platform core packages. | Stable freestanding `core`, collections, allocation, synchronization, I/O, text/Unicode, networking, process, testing, and compatibility tiers. Current hosted slices are useful but narrow. |
| Packages and reproducible distribution | Release SBOM is a neighboring score-1 release-assurance signal; package, registry, and reproducibility domains remain at score 0, and no coarse aggregate is defined. | Cargo provides an integrated resolver, registry, lockfile, credential and build-script model; SwiftPM is part of the official toolchain; C++ has multiple established build/package ecosystems despite no single ISO package manager. | Production registry operations, durable recovery, credential isolation, semantic-version resolution policy, yanking/advisories, mirrors, offline/vendor workflows, compatibility testing, and immutable exact-commit multi-host release evidence. |
| Diagnostics, formatter, IDE, debugger, and build performance | No directly corresponding score-1 domain; canonical evidence remains at score 0. | Mature ecosystems provide incremental builds, indexing, language servers, debuggers, profilers, sanitizers, coverage, and large-project performance histories. | Stable diagnostic compatibility, incremental compilation, persistent indexing, debugger/profiler integration, coverage/sanitizers, bounded build graph execution, and published regression envelopes. A preview LSP/formatter is not toolchain parity. |
| Performance and resource evidence | No directly corresponding score-1 domain; canonical evidence remains at score 0. | C++, Rust, and Swift have optimizing compilers, profilers, target-specific code generation, and extensive production workloads. | Representative compile-time, runtime, memory, binary-size, tail-latency, and energy baselines on supported hosts and devices. Generated C++ speed cannot be attributed to Nebula without controlled evidence. |
| Desktop/mobile application platform | Hosted models cannot raise OS-substrate maturity; canonical OS evidence remains at score 0. | Swift is the primary product reference for Apple application ergonomics and input responsiveness; C++ has mature native UI stacks; Rust has growing cross-platform UI ecosystems. | Production renderer/layout/text/accessibility, native windows, focus/IME, platform keyboard adapters, mobile hardware touch, compositor timing, packaging, lifecycle, and physical-device evidence. The hosted model now exercises a semantic standard-command catalog, separate touch-prediction and gesture-arbitration rules, and policy-gated debug ingress based on externally supplied claims in separately linked components, but those algorithms do not close product integration or device gates. |
| Freestanding runtime and OS suitability | Every T2-T5 substrate domain scores 0. | C++ has decades of kernel/firmware use; Rust has a mature `no_std` model and supported embedded targets; Embedded Swift demonstrates a constrained freestanding direction but remains explicitly experimental. | Startup, panic, allocation, target descriptions, linked image, boot, interrupts, MMU/memory, scheduler, syscalls/capabilities, drivers, storage, networking, isolation, userspace, update/recovery, and product shell. |

The repository-wide 400-logical-line ratchet for reviewed hand-maintained source now blocks growth
and rejects new oversized modules, subject to its explicit upstream/generated exclusions, but it is
containment rather than completed decomposition. The reviewed legacy baseline still contains 100
oversized files; the largest include `cli/tooling.cpp` (7,019),
`runtime/nebula_runtime.hpp` (6,271), `cli/main.cpp` (4,815), and
`frontend/typecheck.cpp` (4,087). These are concrete maintainability, compile-time, reviewability,
and change-isolation risks. They must be split by responsibility over time; the existing exact-count
allowances must never be interpreted as a mature-language architecture gate passing.

## What to Borrow from Each Reference

### C++: substrate reach and performance accountability

Borrow the rigor of the object model, target layouts, calling conventions, constant evaluation,
zero-overhead abstraction tests, multi-vendor conformance, debugger/profiler integration, and broad
native interoperability. Do not copy C++'s accidental complexity or make unchecked memory behavior
the default.

### Rust: safety contract and cohesive developer workflow

Rust is the primary reference for ownership, borrowing, explicit unsafe boundaries, `core` versus
hosted `std`, trait-based abstraction, edition migration, Cargo-style identity/lock/vendor behavior,
target tiers, and compiler diagnostics. Nebula should match the clarity and testability of those
contracts before claiming comparable safety; similar keywords or region syntax are insufficient.

### Swift: product ergonomics, isolation, and interaction quality

Swift is the primary reference for approachable generics/protocols, staged language modes,
actor/isolation diagnostics, C-family interoperability, package/IDE integration, and a coherent
desktop/mobile developer experience. For UniverseOS interaction, borrow semantic keyboard commands,
touch lifecycle, coalesced/predicted sample handling, accessibility, UI automation, and measured
input responsiveness. Do not hard-code Apple key codes or describe simulator behavior as physical
device evidence.

## Release Decisions

### General-purpose language parity: no-go

The canonical current-worktree snapshot is not at levels 1-2: 149 of 151 domains score 0, only
frontend completeness and release SBOM score 1, and none scores 2 or higher. Against a supported or
mature reference capability at level 4-5, the two score-1 domains remain three to four ordinal rungs
away, while score-0 domains remain four to five rungs away. These distances are per-domain and are
not a percentage or schedule. The largest structural gaps remain the absence of a supported
independent backend, freestanding runtime, broad standard library, stable compatibility policy, and
sustained external ecosystem evidence. A narrow hosted product release can have its own bounded
support statement; it must not be marketed as mature-language parity.

### Standalone UniverseOS release: no-go

All 93 T2-T5 OS-substrate domains remain at score 0. At T1, 55 of 57 domains score 0 and only the two
named domains score 1. The register still contains 180 open gaps (26 Critical, 73 High, 81 Medium),
and the 15 hard gates comprise five score-0 Experimental gates, two score-1 Experimental gates, and
eight score-0 Planned gates. Desktop shortcut, mobile touch, debug-control, and input-performance
designs are downstream of language safety, ABI/backend, freestanding runtime, boot, kernel, driver,
compositor, identity, transport, and process-isolation gates. Hosted reference models may validate
schemas and algorithms, but cannot establish a standalone OS, a remotely controllable phone, or
iOS-class fluidity.

## Shortest Dependency-Respecting Path

1. Freeze language, ownership, unsafe, concurrency, ABI, and compatibility contracts.
2. Establish an independent backend/bootstrap and a freestanding `core`/runtime.
3. Close package/distribution, incremental tooling, debugger, and cross-host release gates.
4. Produce linked, reproducible, bootable artifacts before kernel subsystem work is credited.
5. Build kernel, drivers, process isolation, userspace, compositor, and update/recovery behind
   separate evidence gates.
6. Promote the bounded hosted input model into a production shared core, then implement independent
   desktop and mobile hardware adapters; connect debug control only after identity, transport,
   on-device consent, permission, and downstream reset-routing boundaries exist.
7. Close physical keyboard/touch and input-to-present performance gates on every claimed device
   class before using “fluid” or mature-platform language.
