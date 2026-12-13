import { execute, formatSource } from "./commands";
import { explainRequest, renderExplanation } from "./explain";
import * as path from "node:path";
import * as vscode from "vscode";
import {
  LanguageClient,
  LanguageClientOptions,
  ServerOptions,
  TransportKind,
} from "vscode-languageclient/node";

let client: LanguageClient | undefined;
let transition: Promise<void> = Promise.resolve();
let outputChannel: vscode.LogOutputChannel | undefined;
let lspCompletionAvailable = false;

const vscodeLanguageSelector: vscode.DocumentSelector = [
  { language: "nebula", scheme: "file" },
];

const clientDocumentSelector: LanguageClientOptions["documentSelector"] = [
  { language: "nebula", scheme: "file" },
];

const keywordCompletions = [
  "async",
  "await",
  "break",
  "continue",
  "else",
  "enum",
  "extern",
  "fn",
  "for",
  "if",
  "import",
  "let",
  "match",
  "module",
  "region",
  "return",
  "shared",
  "struct",
  "unique",
  "unsafe",
  "ui",
  "view",
  "while",
];

function nebulaBinaryPath(): string {
  return vscode.workspace.getConfiguration("nebula").get<string>("binaryPath", "nebula");
}

function ensureOutputChannel(): vscode.LogOutputChannel {
  if (outputChannel === undefined) {
    outputChannel = vscode.window.createOutputChannel("Nebula", { log: true });
  }
  return outputChannel;
}

async function runNebula(
  args: readonly string[],
  cwd?: string,
  signal?: AbortSignal,
): Promise<string> {
  const channel = ensureOutputChannel();
  const executable = nebulaBinaryPath();
  channel.info(`[cmd] ${executable} ${args.join(" ")}`);
  try {
    const { stdout, stderr } = await execute(executable, args, cwd, signal);
    if (stderr) channel.info(stderr.trimEnd());
    return stdout;
  } catch (error) {
    if (signal?.aborted) throw new vscode.CancellationError();
    channel.error(String(error));
    channel.show(true);
    throw error;
  }
}

async function startLanguageClient(): Promise<boolean> {

  const serverOptions: ServerOptions = {
    command: nebulaBinaryPath(),
    args: ["lsp"],
    transport: TransportKind.stdio,
  };

  const clientOptions: LanguageClientOptions = {
    documentSelector: clientDocumentSelector,
    outputChannel: ensureOutputChannel(),
  };

  const next = new LanguageClient("nebula", "Nebula Language Server", serverOptions, clientOptions);
  try {
    await next.start();
    client = next;
    lspCompletionAvailable = next.initializeResult?.capabilities?.completionProvider !== undefined;
    return true;
  } catch (error) {
    ensureOutputChannel().error(String(error));
    await next.dispose();
    void vscode.window.showWarningMessage(
      "Nebula language server failed to start. Local editor features remain available.",
    );
    return false;
  }
}

// A settings change can arrive during a manual restart. Dispose the previous
// client before starting another and keep shutdown in the same queue.
function changeLanguageClient(start: boolean): Promise<boolean> {
  const current = transition.then(async () => {
    if (client !== undefined) {
      await client.dispose();
      client = undefined;
      lspCompletionAvailable = false;
    }
    return start && startLanguageClient();
  });
  transition = current.then(
    () => undefined,
    error => ensureOutputChannel().error(String(error)),
  );
  return current;
}

function wholeDocumentRange(document: vscode.TextDocument, length: number): vscode.Range {
  const start = new vscode.Position(0, 0);
  const end = document.positionAt(length);
  return new vscode.Range(start, end);
}

async function formatNebulaDocument(
  document: vscode.TextDocument,
  token: vscode.CancellationToken,
): Promise<vscode.TextEdit[]> {
  if (token.isCancellationRequested) throw new vscode.CancellationError();
  const version = document.version;
  const original = document.getText();
  const cwd = vscode.workspace.getWorkspaceFolder(document.uri)?.uri.fsPath;
  const controller = new AbortController();
  const subscription = token.onCancellationRequested(() => controller.abort());
  try {
    const formatted = await formatSource(document.fileName, original, async file => {
      await runNebula(["fmt", file], cwd, controller.signal);
    });
    if (token.isCancellationRequested || document.isClosed || document.version !== version) {
      throw new vscode.CancellationError();
    }
    return formatted === original ? [] : [vscode.TextEdit.replace(wholeDocumentRange(document, original.length), formatted)];
  } finally {
    subscription.dispose();
  }
}

function activeNebulaEditor(): vscode.TextEditor | undefined {
  const editor = vscode.window.activeTextEditor;
  if (editor?.document.languageId !== "nebula") {
    return undefined;
  }
  return editor;
}

async function explainSymbol(): Promise<void> {
  const editor = activeNebulaEditor();
  if (editor === undefined) {
    vscode.window.showWarningMessage("Open a Nebula file first.");
    return;
  }

  const document = editor.document;
  if (document.uri.scheme !== "file" || document.isDirty) {
    void vscode.window.showWarningMessage("Save the Nebula file before explaining a symbol.");
    return;
  }

  const version = document.version;
  const cursor = editor.selection.active;
  const range = document.getWordRangeAtPosition(cursor);
  const symbol = range ? document.getText(range) : "";
  const request = explainRequest(document.fileName, document.lineAt(cursor.line).text, cursor, symbol);
  const cwd = vscode.workspace.getWorkspaceFolder(document.uri)?.uri.fsPath;
  const output = await runNebula(request.args, cwd);
  if (document.isClosed || version !== document.version) {
    throw new vscode.CancellationError();
  }

  const channel = ensureOutputChannel();
  let lines: string[];
  try {
    lines = renderExplanation(output, request);
  } catch (error) {
    channel.error(String(error));
    channel.show(true);
    void vscode.window.showErrorMessage("Nebula returned an invalid or incompatible explanation.");
    return;
  }

  const location = [document.fileName, request.line, cursor.character + 1].join(":");
  channel.appendLine(symbol ? "symbol " + symbol : "cursor " + location);
  channel.appendLine(lines.length ? lines.join("\n") : "No matching entries.");
  channel.show(true);
  void vscode.window.showInformationMessage(
    symbol ? `Nebula explain completed for ${symbol}.` : "Nebula explain completed for the current cursor position.",
  );
}

async function createNewProject(): Promise<void> {
  const parent = await vscode.window.showOpenDialog({
    canSelectFiles: false,
    canSelectFolders: true,
    canSelectMany: false,
    openLabel: "Select Parent Folder",
  });
  if (!parent || parent.length === 0) {
    return;
  }

  const projectName = await vscode.window.showInputBox({
    prompt: "Nebula project name",
    validateInput: (value) => (value.trim().length === 0 ? "Project name is required" : undefined),
  });
  if (!projectName) {
    return;
  }

  const target = path.join(parent[0].fsPath, projectName);
  await runNebula(["new", target], parent[0].fsPath);
  void vscode.commands.executeCommand("vscode.openFolder", vscode.Uri.file(target), true);
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  context.subscriptions.push(ensureOutputChannel());
  await changeLanguageClient(true);

  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration(async (event) => {
      if (event.affectsConfiguration("nebula.binaryPath")) {
        await changeLanguageClient(true);
      }
    }),
  );

  context.subscriptions.push(
    vscode.languages.registerDocumentFormattingEditProvider(vscodeLanguageSelector, {
      provideDocumentFormattingEdits(document, _options, token) {
        return formatNebulaDocument(document, token);
      },
    }),
  );

  context.subscriptions.push(
    vscode.languages.registerCompletionItemProvider(vscodeLanguageSelector, {
      provideCompletionItems() {
        if (client !== undefined && lspCompletionAvailable) {
          return [];
        }
        return keywordCompletions.map((keyword) => {
          const item = new vscode.CompletionItem(keyword, vscode.CompletionItemKind.Keyword);
          item.insertText = keyword;
          return item;
        });
      },
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("nebula.explainSymbol", explainSymbol),
    vscode.commands.registerCommand("nebula.newProject", createNewProject),
    vscode.commands.registerCommand("nebula.restartLanguageServer", async () => {
      if (await changeLanguageClient(true)) {
        void vscode.window.showInformationMessage("Nebula language server restarted.");
      }
    }),
  );
}

export async function deactivate(): Promise<void> {
  await changeLanguageClient(false);
  outputChannel = undefined;
}
