# UniverseOS hosted input reference model

This directory is an experimental C++20 policy and algorithm model. It is
built only for its own tests and hosted benchmark. It is not linked into the
Nebula compiler, copied into generated runtime headers, installed, or consumed
by `official/nebula-ui`.

The model provides bounded event admission, desktop shortcut semantics and a
transactional macOS-inspired standard-command catalog, mobile contact and
gesture state, an atomic debug-input ingress, and bounded latency bookkeeping.
The standard catalog consumes a platform-supplied semantic key map instead of
embedding native scan codes, remains extensible until explicitly frozen, and
shares stable command identifiers with future menus and accessibility actions.
All hot-path state has compile-time or configuration-time bounds. Hot paths do
not perform I/O and do not depend on process-global state. The device-side
owner supplies normalized monotonic timestamps; remote messages do not supply
rate-limit time, payload size, or queue depth.

The build graph exposes independent `core`, `desktop`, `mobile`, `debug`, and
`metrics` component targets. Each test links only the layer it exercises; the
`model` target is an explicit compatibility aggregate, not an excuse for
cross-layer source dependencies.

Every mutable model instance has one owner and must receive serialized calls.
`BoundedInputQueue`, `MobileTouchModel`, `GestureArena`, `DebugInputIngress`, and
`InputMetrics` are intentionally not thread-safe and contain no internal
locking. One `DebugInputIngress` belongs to one serialized input owner; it is
not a process singleton and is neither copyable nor movable. Adapters with
multiple device or debug producer threads must first use a bounded MPSC/mailbox
or equivalent serialization boundary, establish one deterministic event order,
and only then call these model APIs from the owner.
Hot event loops retain caller-owned `QueueDrain`, `DebugAuthorizedDrain`,
`DebugIngressAdmission`, and `DebugLifecycleUpdate` storage and use
`drain_into`, `submit_into`, and `tick_into`. The value-returning forms remain
convenience wrappers for tests and control paths, not the maximum-profile frame
path.

The names `UOS-INPUT-001`, `UOS-DESKTOP-001`, `UOS-TOUCH-001`,
`UOS-DEBUG-001`, and `UOS-LATENCY-001` remain proposed evidence labels. This
experiment is not gate implementation evidence and is intentionally absent
from the UniverseOS gate registry.

In particular, this directory does not provide hardware drivers, window-server
focus, platform IME integration, physical keyboard or touch validation, a
compositor, frame presentation, remote transport, authentication, device
binding, an on-device consent UI, or phone control. The benchmark measures
hosted algorithm execution only; it is not physical input-to-photon latency
evidence and cannot support an iOS-like responsiveness claim. Hosted hitch
counts are threshold exceedances, not compositor missed-frame or presentation
acknowledgement evidence.

Debug policy consumes authentication, device-binding, and capability claims
from a future external transport/identity boundary; it does not create or
verify those claims. The only debug-authority queue is private to
`DebugInputIngress`: the ingress assigns the session producer, bound device,
target-side capture time, and synthetic source before it atomically authorizes
and admits the same event. Key and touch capabilities are explicit; text/IME is
separate and default-off; direct command and focus injection are not supported.
An event projected beyond the configured queue-depth limit is rejected with
`QueueLimit` before it consumes sequence or rate state; this is recoverable,
bounded backpressure and keeps the session active. Secure-surface transitions,
expiry, lock, consent withdrawal, developer-mode exit, transport close, user
switch, and surface destruction use the same bounded session-reset path. An
unexpected lower-queue overflow despite the projection is treated as an
invariant failure and takes that fail-closed reset path. The reset discards
undelivered events and reports only state already delivered downstream,
avoiding ghost releases.
The ingress rejects a new session until the owner acknowledges that this reset
barrier has been ordered into the downstream router.

Session identifiers cannot be reused within one policy object. Persistent
replay protection across process restarts, transport-wide attempt rate limits,
secure UI classification, and a consumer implementation of the reset barrier
belong to future production identity, transport, and routing layers and are not
provided here.
