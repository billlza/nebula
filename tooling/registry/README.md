# Nebula Hosted Registry

This directory contains the hosted registry service and client that ship with Nebula release
artifacts.

Current capabilities:

- immutable versioned package publish over HTTP
- bearer-token protected API
- package list and search endpoints
- package archive download and local mirror sync
- `fetch` helper that mirrors remote exact-version dependencies into a local registry root, then runs `nebula fetch`
- client-side request timeout control via `--timeout-seconds` / `NEBULA_REGISTRY_TIMEOUT_SECONDS`
- one portable package-identity contract shared by client and server
- bounded HTTP and archive processing with manual, link-rejecting extraction
- same-filesystem staging, package locks, immutable commits, and force-replacement rollback

Service:

```bash
NEBULA_REGISTRY_TOKEN=dev-token python3 tooling/registry/server.py serve \
  --root /tmp/nebula-registry \
  --host 127.0.0.1 \
  --port 8080
```

`--token` defaults to `NEBULA_REGISTRY_TOKEN`. The built-in service is plain HTTP, so every
non-loopback bind is rejected by default even when a bearer token is configured. Keep it on loopback
behind a TLS terminator. The explicit `--allow-insecure-non-loopback` escape hatch is intended only
for an already isolated development network; it does not make bearer credentials or packages safe
from an on-path attacker. The client likewise accepts plain HTTP only for loopback endpoints.

Use `--port 0` to let the operating system select a port. `--port-file PATH` publishes
the selected port as decimal digits by atomic replacement. Add `--announce-ready` to receive one
JSON line on standard error after the socket is listening and any requested port file has been
published. For example, `{"event": "registry_listening", "port": 49152}` identifies the selected
port. Supervisors can then verify the file and request `GET /healthz`.

Client:

```bash
# Assume NEBULA_REGISTRY_TOKEN was injected by a credential manager or CI secret store.
python3 tooling/registry/client.py --server http://127.0.0.1:8080 push examples/hello_api
python3 tooling/registry/client.py --server http://127.0.0.1:8080 list
python3 tooling/registry/client.py --server http://127.0.0.1:8080 search hello
python3 tooling/registry/client.py --server http://127.0.0.1:8080 fetch /path/to/project
```

Installed-binary path:

- release archives carry these helpers under `tooling/registry`
- install prefixes place these helpers under `share/nebula/registry`
- installed `nebula` binaries can call the bundled client through a helper-backed path after a
  credential manager or CI secret store has populated `NEBULA_REGISTRY_TOKEN`:
  - `nebula publish ... --registry-url URL`
  - `nebula fetch ... --registry-url URL`
  - `nebula update ... --registry-url URL`
- `--registry-token` remains accepted by `nebula`, but an environment input avoids placing the
  credential in the outer command line. Nebula always transfers the resolved credential to the
  bundled client through its child-local `NEBULA_REGISTRY_TOKEN`, never through helper argv.
- you can also invoke the installed helpers manually when needed:

```bash
NEBULA_REGISTRY_TOKEN=dev-token python3 "$PREFIX/share/nebula/registry/server.py" serve --root /tmp/nebula-registry --host 127.0.0.1 --port 8080
# Assume NEBULA_REGISTRY_TOKEN was injected without placing its value in shell history.
python3 "$PREFIX/share/nebula/registry/client.py" --server http://127.0.0.1:8080 list
```

Design notes:

- The hosted registry stores the same package tree shape as the local registry.
- The client preserves existing `nebula.lock` semantics by mirroring remote packages into a local registry root before calling `nebula fetch`.
- Package publish stages the package with `nebula publish`. The client checks the bytes streamed
  into the archive against both the validated package snapshot and a fresh read of the tree.
  If either check fails, publication stops before upload.
- Package names match `[a-z0-9][a-z0-9_-]{0,127}`; `std` and non-portable Windows device names are
  rejected. Exact versions match `[0-9a-z][0-9a-z._+-]{0,127}`. The canonical lowercase grammar
  keeps version-to-path identity injective on case-insensitive filesystems and remains a path
  identity rather than a claim of full SemVer parsing.
- URL path components are decoded exactly once and then validated. The client percent-encodes the
  complete identity component with no additional safe characters.
- Registry base URLs must be absolute `http` or `https` URLs without userinfo, query, or fragment;
  plain HTTP is loopback-only and always bypasses environment or OS proxy configuration. Remote
  HTTPS continues to use configured proxies. Same-origin redirects retain authorization,
  cross-origin redirects remove it, HTTPS-to-HTTP downgrade is forbidden, and redirects cannot
  cross the loopback trust boundary.
- The registry root, managed package ancestors, package trees, archive members, manifests, and
  metadata reject symbolic links and Windows reparse points. Downloaded manifest and metadata
  identities must both match the requested URL identity before commit.
- Staging and rollback directories are unique children of the configured registry root. Package
  locks serialize readers and writers. Forced replacement renames the old tree to rollback state,
  renames the complete staged tree into place, and restores the old tree if publication fails; it
  never deletes the committed tree before a replacement is ready.
- The configured registry root, its writable ancestors, and authority to rename or replace that
  namespace are a trusted local-configuration boundary. Private staging protects transaction-owned
  contents inside that namespace; it is not a sandbox against the same OS principal,
  administrator/root, or another actor that can replace the namespace.
- Archive metadata is normalized and extraction creates directories as `0700` and files as `0600`
  on POSIX. These hashes and tree comparisons detect equality/corruption; they are not package
  authenticity signatures.
- The bundled helper requires Python 3.11+ because it uses `tomllib`; Nebula preflights that
  requirement for `--registry-url` workflows and reports an explicit error when the helper runtime
  is missing or too old. Set `PYTHON` when the compatible interpreter is not the default command
  on the host.

Resource limits:

| Resource | Limit |
| --- | ---: |
| JSON response | 1 MiB |
| Compressed upload/download/archive | 64 MiB |
| Single extracted file | 64 MiB |
| Total extracted package | 256 MiB |
| Archive members and expanded tree entries, including implicit parent directories | 10,000 each |
| Archive path | 1,024 UTF-8 bytes |
| Archive path component | 255 UTF-8 bytes |
| Exact dependencies per manifest | 256 |
| Mirrored dependency closure | 1,024 packages |
| Concurrent server requests | 64 |
| Aggregate request header fields | 64 KiB |
| Client/server request timeout | finite, greater than zero, at most 300 seconds |

Archives reject duplicate paths, file/directory type collisions, links, devices, FIFOs, special
entries, unsafe components, truncated payloads, and declared or observed size overflow. HTTP
publish requires exactly one valid `Content-Length`, rejects transfer encoding, and reads exactly
the declared bounded body. Request-line and header parsing use one absolute deadline; oversized
header fields receive `431`, expired parsing receives `408`, and either condition closes the
connection before authorization.

Current non-goals:

- multi-tenant auth or user accounts
- delta sync
- package signatures
- registry-side dependency solving
- teaching the core resolver about HTTP sources directly
