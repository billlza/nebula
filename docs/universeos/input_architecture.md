# UniverseOS Input and Interaction Architecture

Status: design contract. Nothing in this document is evidence that the current repository has a
desktop input stack, a mobile touch stack, a compositor, or a remotely controllable phone. Those
claims require the gates and physical-device evidence defined below.

## Goals

- Keep one platform-neutral input model without forcing desktop and mobile to share platform
  policy.
- Give desktop applications familiar, discoverable keyboard commands and configurable shortcuts.
- Give mobile surfaces a touch-first path with explicit touch lifetimes, gesture arbitration, and
  low-latency rendering support.
- Allow a paired development computer to drive a mobile target through a separately authorized
  debug adapter, never through the production application input API.
- Bound memory, work, and latency at every queue and process boundary.
- Keep modules small and single-purpose. Source-file length is a maintainability signal, not a
  performance metric; runtime performance must be established with input-to-present measurements.

## Profiles Are Separate Products

`desktop` and `mobile` are target profiles above a shared event substrate. They are not runtime
flags inside one large UI module.

| Profile | Owns | Must not own |
| --- | --- | --- |
| Shared input core | monotonic event identity, device/surface identity, bounded queues, routing result, tracing | keyboard layout policy, gesture policy, debug transport |
| Desktop input | key transitions, modifiers, text composition boundary, focus routing, command catalog, shortcut resolution | touch recognition, remote-debug authorization |
| Mobile input | touch phases, coalesced samples, temporary predictions, gesture arena, mobile focus and system gestures | desktop menu policy, keyboard-layout interpretation |
| Compositor input bridge | frame snapshot, hit-test target, input-to-present correlation | device decoding, command definitions, debug authentication |
| Debug control adapter | authenticated development session, capability scope, sequence/replay checks, synthetic-source labeling | production focus policy, shell access, memory access, direct compositor mutation |

The dependency direction is:

```text
device adapter -> shared input core -> desktop command router ------+
                                  -> mobile gesture router ---------+-> compositor bridge
debug transport -> debug control adapter -> shared input ingress ---+
```

The shared core never imports a desktop, mobile, compositor, or debug adapter. A compositor consumes
routed actions and pointer/touch state; it does not decode hardware packets or authorize debug
sessions.

## Desktop Keyboard and Command Layer

Desktop input uses three different data paths:

1. A physical-key path records press, release, repeat, physical location, modifier state, device,
   surface, and a monotonic timestamp.
2. A text path carries composition updates and committed text from the platform input method. Key
   events must not be reinterpreted as text.
3. A semantic-command path maps a context and shortcut to a stable command identifier such as
   `edit.undo`, `file.save`, or `window.close`.

The command catalog is authoritative. Menus, command-palette entries, accessibility actions, and
shortcuts all refer to the same command identifier. Platform adapters provide default bindings;
applications may add commands without repurposing a standard binding for an unrelated operation.
User overrides are data, not conditionals scattered through event handlers.

Shortcut resolution must account for:

- active surface, focused responder, modal scope, and whether text composition is active;
- physical key identity separately from the localized character produced by the current layout;
- ordered modifiers and key-up symmetry;
- repeat policy per command;
- deterministic conflict reporting rather than first-registration-wins behavior;
- accessibility and full-keyboard-navigation ownership of reserved combinations.

The macOS reference is semantic, not an instruction to hard-code Apple key codes. In particular,
UniverseOS should preserve familiar standard commands, use the primary platform modifier for common
application commands, and keep menu/shortcut discoverability aligned. Other desktop adapters map
the same command identifiers to their native conventions.

The hosted reference model now carries a transactional standard catalog for familiar file, edit,
application, and window commands. Its bindings consume a platform-supplied semantic key map:
`Primary` becomes Command on Apple-style desktops and Control on other desktop profiles, while the
active keyboard-layout adapter owns the physical-key mapping. Applications may extend the catalog
before it is frozen; a conflicting or invalid install leaves the resolver unchanged. This is
algorithm evidence only, not physical-keyboard, menu, accessibility, layout, or IME integration.

## Mobile Touch and Gesture Layer

Each real contact has a stable contact identifier and exactly one terminal phase:

```text
began -> moved* -> ended
                 -> cancelled
```

The touch sample contains surface-local coordinates, device and surface identity, monotonic capture
time, pressure/tilt data when supported, and a source classification. An interruption must produce
`cancelled`; it must never be converted into a normal `ended` event.

One delivered batch may contain:

- actual samples used to advance authoritative state;
- coalesced historical samples used when higher spatial fidelity is useful;
- predicted samples used only for temporary presentation.

Predictions are never committed as application state, gesture history, or durable input. Every new
actual event invalidates older predictions for the same contact/stream before the next render
snapshot; predictions for other contacts remain independent. Coalesced samples are strictly older
than their frame's authoritative actual sample. A platform API that includes the terminal actual
sample in its coalesced collection must remove that duplicate at the adapter boundary. Consumers opt
into coalesced or predicted data so ordinary controls do not pay their processing cost.

The actual samples in one frame form an atomic set, not an allocation-order protocol. Lifecycle and
timestamp checks use the state before the frame; existing contacts are advanced before new contact
identities consume slots. A terminal sample may therefore release capacity for a new `began` sample
in the same frame regardless of their array order, while any invalid sample leaves the whole frame
uncommitted.

Gesture recognition is a separate state machine over touch sequences. Recognizers declare the
contacts they observe and their arbitration relationship. The arena resolves competing tap, pan,
pinch, long-press, edge/system, and application recognizers deterministically. A view or application
receives a semantic gesture only after arbitration; it does not inspect another recognizer's mutable
state.

## Development Computer Control of a Mobile Target

Remote debug control is a Level 2 security boundary because an attacker who can inject input can act
with the current user's application privileges. The expected attacker can be on the local network,
can replay captured traffic, or can control an untrusted development process. The adapter therefore
requires all of the following before accepting an event:

- a development build or explicitly enabled developer mode;
- an on-device pairing/consent step and a visible active-session indicator;
- an authenticated, device-bound session supplied by the future transport/identity subsystem;
- a broad external `input.inject` claim narrowed again by the on-device session to explicit key,
  touch, or separately enabled text/IME event classes, a named surface, user/surface generation,
  and an expiry;
- monotonically increasing sequence numbers and duplicate/replay rejection;
- bounded event rate, payload size, queue depth, and session lifetime;
- immediate on-device revocation and session teardown on lock, user switch, or developer-mode exit;
- synthetic-source labeling that applications cannot forge or erase.

One device-side input owner must hold the debug policy and its debug-authority queue behind a single
ingress. The remote transport supplies decoded event intent, not authoritative time, payload size,
queue depth, producer identity, device identity, or source classification. The owner samples its
local monotonic clock, derives canonical payload size and projected post-admission depth, assigns the
session producer/device/source, and authorizes and admits that same event without exposing a reusable
authorization object. A secure-surface transition is serialized on this same owner before another
submit or drain.

Direct semantic command and focus injection are forbidden: debug keys and touches still pass through
the normal shortcut, hit-test, focus, secure-surface, and permission routers. Text/IME injection is a
separate default-off capability. Input observation is also a separate future capability with a
secure-text privacy policy; the hosted reference model implements no observation channel.

An event whose projected post-admission depth exceeds the session limit is rejected with
`QueueLimit` without consuming its sequence number or rate token. This is a recoverable bounded
backpressure result, not a teardown. If lower queue admission nevertheless reports overflow, the
projection/admission invariant has diverged and the ingress fails closed through session reset.

Every teardown path emits one bounded session discontinuity before a new session can deliver events.
It discards events not yet delivered and identifies keys, text compositions, and touch streams that
the downstream router has already observed, so the router can release state without inventing ghost
key-up or touch-cancel events. The ingress must not admit a new session until that reset barrier is
acknowledged as ordered into the downstream router. Expiry must be driven by the owner timer even
when no new input arrives.

This channel does not expose a shell, arbitrary file access, arbitrary memory access, production
credentials, or a back door around focus and permission policy. A concrete cryptographic protocol
must be selected by the transport/identity security gate; this document does not invent one before
that threat model and key lifecycle exist.

## Bounded Queues and Backpressure

Every surface owns a bounded ingress queue. Its capacity is a target-profile value recorded with the
performance evidence. Queue behavior is event-class specific:

Each mutable queue, touch, debug-policy, and metrics instance has exactly one event-loop/executor
owner and receives serialized calls. These hot-path models are not internally thread-safe and do
not add locks. If device or debug adapters have multiple producer threads, they must cross a bounded
MPSC/mailbox or equivalent serialization boundary first, establish a deterministic total order and
normalized timestamps, and only then call shared input ingress. The adapter-side concurrency
primitive and wakeup policy are production dependencies, not capabilities supplied by the hosted
reference model.

- `moved` samples may be coalesced by contact while retaining the newest actual sample and timing
  range;
- predicted samples may be dropped first because they are temporary;
- predicted samples advance presentation sequence order but never the authoritative capture-time or
  lifecycle watermark; a new actual sample removes same-stream queued predictions in one stable
  linear compaction before coalescing or capacity checks;
- `began`, `ended`, `cancelled`, key transitions, focus changes, and semantic commands are never
  silently dropped;
- if a non-coalescible event cannot be admitted, the boundary returns an explicit overflow error,
  cancels affected sequences where required, and increments an observable counter;
- producers cannot extend a deadline by slow-drip delivery.

The render thread consumes an immutable per-frame snapshot. Device I/O, network I/O, unbounded
allocation, gesture registration, and command-catalog mutation are forbidden in frame submission.
Maximum-profile queue and debug-result storage is caller-owned and reused across frames. Returning
and value-initializing a capacity-sized event or stream array on every sparse drain, submit, or
lifecycle tick is not an acceptable production hot path; value-returning APIs are compatibility
wrappers for control paths.

## Performance Evidence

Average FPS is insufficient. Each actual input batch carries a trace identifier through these
timestamps:

1. hardware or debug-adapter capture;
2. shared ingress acceptance;
3. routing/gesture decision;
4. application state commit;
5. compositor submission;
6. presentation acknowledgement when the target can provide it.

Evidence records p50, p95, p99, maximum, queue high-water mark, coalesced count, dropped-prediction
count, overflow count, missed-frame count, and hitch time. Thresholds are declared per device class
and refresh rate; they are not silently relaxed when a slower target runs. Tests cover 60 Hz and
high-refresh profiles, burst input, multiple contacts, cancellation, focus changes, and debug-input
backpressure. Physical-device evidence is required for a fluidity claim.

Apple's hitch metric is useful as a reference: animation interruptions are measured over time, not
hidden inside an average frame rate. UniverseOS should retain raw histograms and the target profile
so regressions can be compared across releases without conflating different hardware.

## Module and File Boundaries

The intended production layout is responsibility-based:

```text
runtime/input/core/          event identity, phases, queue, immutable snapshot
runtime/input/desktop/       key transitions, text boundary, focus, commands, shortcuts
runtime/input/mobile/        touch batches, prediction lifetime, gesture arena
runtime/input/compositor/    hit-test/routed-action snapshot and presentation correlation
runtime/input/debug/         session capability, replay window, rate and payload bounds
runtime/input/metrics/       input-to-present trace and histogram aggregation
platform/<target>/input/     hardware and native-platform adapters only
```

New logic files should normally remain at or below 400 logical lines and expose one cohesive public
contract. Crossing that budget triggers a responsibility review; it does not justify mechanical
splitting into mutually dependent fragments. Existing large UI preview modules must be decomposed
before new input logic is added to them.

## Required Gates

| Gate | Required evidence | Explicit non-claim |
| --- | --- | --- |
| `UOS-INPUT-001` | versioned event schema, bounded queue, deterministic replay, cancellation and overflow tests | hosted replay is not a hardware input stack |
| `UOS-DESKTOP-001` | physical keyboard, layout/IME, focus, standard-command, conflict and accessibility tests on every supported desktop target | a macOS adapter does not prove other desktops |
| `UOS-TOUCH-001` | physical multitouch lifecycle, gesture arbitration, coalesced/predicted-sample correctness, rotation/interruption tests | simulator input is not physical touch or latency evidence |
| `UOS-DEBUG-001` | on-device consent, paired session, capability/replay/rate-limit/revocation negatives, deterministic desktop-driven UI flow | debug control is not a production remote-access feature |
| `UOS-LATENCY-001` | immutable physical-device trace bundle with declared refresh/device profile and p50/p95/p99/max/hitch/overflow results | hosted benchmarks are not a mobile fluidity claim |

These gates depend on real window/focus, compositor/presentation, device-driver, time, process,
identity, and transport gates. They must not be marked implemented merely because identifiers appear
in a registry.

## Delivery Order

1. Stabilize `UOS-INPUT-001` with a small, allocation-bounded hosted model and deterministic replay.
2. Implement the desktop command catalog and shortcut resolver independently of platform key codes.
3. Add one physical desktop adapter and menu/focus/IME evidence.
4. Implement the mobile touch batch and gesture arena, then validate on physical touch hardware.
5. Connect immutable input snapshots to the compositor and establish input-to-present tracing.
6. Add the debug adapter only after device identity, pairing, transport, and permission boundaries
   exist.
7. Close the performance gate on each claimed device class before describing the result as fluid.

## Reference Behavior

- [Apple Human Interface Guidelines: Keyboards](https://developer.apple.com/design/human-interface-guidelines/keyboards/)
- [Apple UIKit: Touches, presses, and gestures](https://developer.apple.com/documentation/uikit/touches-presses-and-gestures)
- [Apple UIKit: Handling touches in your view](https://developer.apple.com/documentation/uikit/handling-touches-in-your-view)
- [Apple UIKit: Getting high-fidelity input with coalesced touches](https://developer.apple.com/documentation/uikit/getting-high-fidelity-input-with-coalesced-touches)
- [Apple UIKit: Minimizing latency with predicted touches](https://developer.apple.com/documentation/uikit/minimizing-latency-with-predicted-touches)
- [Apple XCTest and UI automation](https://developer.apple.com/documentation/xctest)
- [Apple: Understanding hitches in your app](https://developer.apple.com/documentation/xcode/understanding-hitches-in-your-app)
