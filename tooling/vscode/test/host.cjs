// Run as a Node launcher, then as the extension test entry point in a fresh VS Code profile.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const { setTimeout: delay } = require("node:timers/promises");

function launch() {
  const [code, binary, extension = path.resolve(__dirname, "..")] = process.argv.slice(2);
  if (!code || !binary) throw new Error("Expected paths to the VS Code executable and Nebula CLI");
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "nebula-extension-"));
  try {
    const user = path.join(root, "profile", "User");
    fs.mkdirSync(user, { recursive: true });
    fs.writeFileSync(path.join(user, "settings.json"), JSON.stringify({
      "nebula.binaryPath": path.join(root, "missing"),
      "telemetry.telemetryLevel": "off",
      "update.mode": "none",
    }));
    const result = spawnSync(path.resolve(code), [
      "--disable-extensions", "--disable-updates", "--disable-experiments",
      "--skip-welcome", "--skip-release-notes", "--use-inmemory-secretstorage",
      "--user-data-dir=" + path.join(root, "profile"),
      "--extensions-dir=" + path.join(root, "extensions"),
      "--extensionDevelopmentPath=" + path.resolve(extension),
      "--extensionTestsPath=" + __filename,
    ], {
      stdio: "inherit",
      timeout: 120_000,
      env: { ...process.env, NEBULA_HOST_TEST_ROOT: root, NEBULA_HOST_BINARY: fs.realpathSync(binary) },
    });
    if (result.error) throw result.error;
    assert.equal(result.status, 0, "VS Code extension test failed");
    assert.equal(fs.readFileSync(path.join(root, "result"), "utf8"), "passed");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
}

async function run() {
  const vscode = require("vscode");
  const root = process.env.NEBULA_HOST_TEST_ROOT;
  const binary = process.env.NEBULA_HOST_BINARY;
  assert.ok(root && binary);
  const config = vscode.workspace.getConfiguration("nebula");
  assert.equal(config.get("binaryPath"), path.join(root, "missing"), "expected a private test profile");
  const extension = vscode.extensions.getExtension("nebula.nebula-vscode");
  assert.ok(extension);
  await extension.activate();
  const file = path.join(root, "星云 projection.nb");
  fs.writeFileSync(file, 'module main\nfn main() -> Void {\n  print("星云🚀星云") print(missing)\n}\n');
  const doc = await vscode.workspace.openTextDocument(file);
  assert.equal(doc.languageId, "nebula");
  const items = await vscode.commands.executeCommand(
    "vscode.executeCompletionItemProvider", doc.uri, new vscode.Position(2, 2),
  );
  assert.ok(items.items.some(item => item.label === "fn"), "offline keywords should be available");

  await config.update("binaryPath", binary, vscode.ConfigurationTarget.Global);
  await vscode.commands.executeCommand("nebula.restartLanguageServer");
  const editor = await vscode.window.showTextDocument(doc);
  const cursor = new vscode.Position(2, 24);
  editor.selection = new vscode.Selection(cursor, cursor);
  assert.equal(doc.getText(doc.getWordRangeAtPosition(cursor)), "missing");
  await vscode.commands.executeCommand("nebula.explainSymbol");
  const hasDiagnostic = () => vscode.languages.getDiagnostics(doc.uri).some(
    diagnostic => (diagnostic.code?.value ?? diagnostic.code) === "NBL-T050",
  );
  for (let i = 0; i < 100 && !hasDiagnostic(); i++) await delay(100);
  assert.ok(hasDiagnostic(), "the restarted language server did not report the missing name");
  fs.writeFileSync(path.join(root, "result"), "passed");
}

if (require.main === module) launch();
else exports.run = run;
