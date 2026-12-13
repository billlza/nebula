# Media Player Validation Probe Preview

The first full-app validation probe is a thin-host media player. It is a forcing app for Nebula's
app-core, app-local substrate, packaging/update, and performance contracts; it is not a reusable app template
and not a claim that Nebula owns the native audio/video renderer.

The repo-local app lives in `examples/thin_host_media_player`. Its V1 implementation keeps the
media-player state machine, command validation, events, snapshots, SQLite receipts, jobs/outbox,
observe markers, and update/recovery markers in Nebula. The C++ host file is only a preview adapter
and command fixture for native shell/UI IR smoke. A separate opt-in native gate compiles a sidecar
probe for libmpv and libtorrent-rasterbar; it proves the host can attach real media dependencies
without moving app business state out of Nebula.

The platform should not pre-build media-player-specific capabilities before the app work needs them.
Generic pieces such as command/event/snapshot envelopes, typed view models, local storage,
background jobs, config preflight, auth principals, telemetry, bundle manifests, update manifests,
and recovery markers belong in Nebula. Domain behavior such as codecs, torrent policy, playback
quality semantics, and media-library UX should be discovered and hardened while building this
validation app. A game, editor, or operations console should be able to stress the same generic
substrate without inheriting media-specific assumptions.

The reusable substrate boundary is tracked in `docs/app_local_substrate.md`; this document should
only add media-player-specific commands once the validation app implementation actually needs them.

## Product Scope

- import local audio/video files
- open, pause, resume, seek, and persist playback observations from the player sidecar
- choose audio quality, video quality, and bitrate policy from explicit app settings
- keep playback state, library metadata, and download/import history in the app data plane
- emit deterministic command/event/snapshot envelopes through `thin-host-bridge.*.v1`
- stage a bundle/update/recovery manifest with crash and telemetry correlation

## Legal Torrent Boundary

Torrent import is preview-scoped to legal media only: public-domain content, open-licensed content,
or media the operator has rights to download. The validation app must not include piracy search,
copyright-bypass, DRM circumvention, tracker scraping for infringing content, or hidden executable
payload handling.

The implementation treats torrent support as a host-owned transport adapter:

- Nebula validates the import request, policy, desired quality, and state transition
- the host or an operator-approved sidecar owns network I/O and the BitTorrent engine
- Nebula receives progress/completion/failure events and persists metadata
- all download events carry `correlation_id`, `state_revision`, source URI hash, and content-policy
  status
- the opt-in real media gate uses libtorrent-rasterbar loopback evidence; the default suite still
  uses deterministic stub progress events for portability

## App-Local Substrate Probe

SQLite remains the default local data plane for this probe:

- library index
- playback preferences
- import queue
- torrent/download receipts
- crash/recovery breadcrumbs

PostgreSQL is included as an optional preview backend for multi-device or server-backed library
metadata:

- opt-in only
- explicit DSN preflight through `nebula-config`
- no automatic SQLite-to-PostgreSQL migration claim
- no claim that PostgreSQL is required for a standalone desktop app

Other platform pieces remain generic capabilities, not media-player-only APIs:

- `nebula-config`: quality defaults, import directories, legal-source policy, secret/path preflight
- `nebula-auth`: internal principal / local operator identity where needed
- `nebula-jobs`: background import, metadata scan, checksum, and download state transitions
- `nebula-observe`: telemetry, crash correlation, import/download progress counters

## First App-Specific Contract Slice

The first skeleton keeps `thin-host-bridge.command.v1` as the wire envelope and defines
`media-player.command.v1` as the Nebula-owned domain command set:

1. `library.import_file`
2. `library.import_torrent`
3. `library.select_item`
4. `playback.set_audio_quality`
5. `playback.set_video_quality`
6. `playback.set_bitrate_policy`
7. `playback.open_selected`
8. `playback.progress`
9. `playback.pause`
10. `playback.resume`
11. `playback.seek`
12. `download.pause`
13. `download.resume`
14. `download.cancel`
15. `download.progress`

Phase1 adds the first true app flow on top of the skeleton:

1. Host exposes a `media-player.host-sidecar.v1` manifest for file picker, codec/player, and torrent
   adapter boundaries.
2. Emit `media-player.event.v1` events with correlation and state revision.
3. Emit a compact `media-player.snapshot.v1` view model for the host, including selected media,
   playback sidecar progress, download progress, and startup recovery recommendation.
4. Persist Nebula-owned SQLite media tables for library items, settings, import tasks, download
   tasks, and recovery diagnostics; app-local receipts remain the generic runtime evidence layer.
5. Reject illegal/unsupported torrent sources explicitly and preserve state.
6. Stage a preview bundle/update/recovery manifest before any native renderer claim.

The long-run preflight for this validation app is:

```bash
python3 scripts/verify_thin_host_media_player_app.py --binary ./build/nebula
```

Both verification scripts build a temporary copy of the example. Each run prints the new
directory it creates under `--out-root`. This directory retains the bundle and scenario
databases, separate from an interactive launch.

The feasibility script stages the bundle assets, builds the entry binary and runs the default,
phase1 and rejection scenarios. Its restart rehydration probe reuses the phase1 receipt database
and Nebula-owned `media.db`. It checks app-local receipts, host snapshot readiness, recovery and
update markers, runtime state and media SQLite rows. The preview gate does not claim a complete
native renderer, notarized package or auto-updater.

The opt-in native media proof is:

```bash
python3 scripts/verify_thin_host_media_player_native.py --binary ./build/nebula
```

It compiles `examples/thin_host_media_player/native/media_sidecar_probe.cpp` with
`clang++ -Wall -Wextra -Werror`, requires `pkg-config` entries for libmpv and libtorrent-rasterbar,
then launches the app in `native_media` mode with the sidecar manifest set to `libmpv-c-api` and
`libtorrent-rasterbar-loopback`. The probe requires a successful TCP listen event on loopback.
It disables peer discovery and automatic port mapping and performs no media download.

This app should advance only after the thin-host app shell closure remains green.
