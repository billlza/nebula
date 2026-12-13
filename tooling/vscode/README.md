# Nebula VS Code Extension

The extension requires VS Code 1.91 or later for the bundled language client. The API
declaration starts at the same minimum and the lockfile pins the current type definitions.

Current features:

- language registration for `.nb`
- syntax highlighting
- incremental document sync plus diagnostics, hover, go-to-definition, references, document
  symbols, workspace symbols, signature help, rename, code actions, semantic tokens, and LSP
  completion through `nebula lsp`
- hover now also surfaces async explain metadata plus service/TLS/HTTP2 transport debug contracts
  for `RequestContext.transport_debug()` helper calls, including stable HTTP/2 phase-event
  `classification.reason` / `classification.detail` metadata
- whole-document formatting through `nebula fmt`
- command palette entries for:
  - `Nebula: Explain Symbol`
  - `Nebula: New Project`
  - `Nebula: Restart Language Server`
- fallback keyword completion only when the language server is unavailable or an older binary does
  not advertise `completionProvider`

Configuration:

- `nebula.binaryPath`: path to the `nebula` CLI binary

Formatting, symbol explanations, and project creation run asynchronously. Commands have a 30-second timeout and a 1 MiB limit per output stream. Cancelling formatting or editing the document discards stale edits.

Explain Symbol reads the saved file. The CLI resolves its package from that file, including
when a workspace contains multiple packages. The extension converts the editor's UTF-16 cursor
to the one-based UTF-8 byte column used by `nebula explain`. It discards results if the document
changes during the query and reports an incompatible CLI response explicitly.

## Development

```bash
cd tooling/vscode
npm ci --ignore-scripts
npm run compile
npm test
```

The language client starts `nebula lsp` on standard input. When the CLI is missing, local
keyword completion remains available. Set `nebula.binaryPath` to the installed CLI to reconnect.

## Extension host test and packaging

Run `npm run bundle` after compiling. The bundle includes the language client and its
runtime dependencies. The VSIX retains their license files. Packaging with `vsce package`
rebuilds the bundle automatically.

Run the integration test on a desktop with a display. Pass the application executable
(on macOS, the file inside `Contents/MacOS`), the built Nebula CLI, and optionally an
unpacked VSIX's `extension` directory. The test uses a temporary profile, checks offline
completion, restores the CLI, and verifies live diagnostics after a server restart.

```bash
node test/host.cjs "$VSCODE_EXECUTABLE" "$NEBULA_BINARY"
```
