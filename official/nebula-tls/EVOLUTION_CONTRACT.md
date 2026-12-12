# Preview TLS transport contract

The `nebula-tls` client authenticates the peer with the configured trust roots,
certificate dates and server name. Its default version policy allows TLS 1.2
and TLS 1.3. The separate `nebula-tls-server` package provides listeners.

## Negotiation and identity

- A caller can select `tls12_only()`, `tls12_or_13()` or `tls13_only()`.
  A single-version policy must reject a peer that only supports the other version.
- The roots-only constructors omit a client identity. A connection to a server
  that requires mutual TLS must fail without a suitable identity. Attach the
  identity explicitly with `with_client_identity(...)`. Trust roots and the
  client certificate serve different purposes.
- `dial_host(...)` uses the supplied host for routing, SNI and name verification.
  With `dial(addr, server_name, ...)`, the verified identity is `server_name`.
  Empty names, embedded NULs and hostname mismatches are rejected.
- `with_alpn_policy(...)` selects the advertised protocols. The HTTP/2 adapter
  requires negotiated `h2`. The stream exposes both the TLS version and the
  negotiated application protocol.
- Default roots come from the pinned curl/Mozilla bundle. A malformed partial
  bundle must be rejected as a whole. OS trust-store integration remains out of scope.

## Regression coverage

`TST-114`, `TST-115`, `TST-147`, `TST-148` and `TST-180` cover the trust and
server-name boundaries. `TST-181` requires TLS 1.3 success and `TST-182` checks
rejection when the caller omits a required client certificate. `TST-227` and
`TST-231` exercise authenticated client identities. `TST-395` links the crypto
and TLS packages into one client and checks version mismatches, expired and
not-yet-valid certificates, ALPN, peer fingerprints and mutual TLS.

Changes to trust, identity or version selection require an explicit API and
matching positive and negative tests. The preview API must not add implicit
credential loading or silent protocol downgrades.
