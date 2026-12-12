import { execute, formatSource } from "./commands";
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
  args: string[],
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

function wholeDocumentRange(document: vscode.TextDocument): vscode.Range {
  const start = new vscode.Position(0, 0);
  const end = document.positionAt(document.getText().length);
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
    return formatted === original ? [] : [vscode.TextEdit.replace(wholeDocumentRange(document), formatted)];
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
  const range = document.getWordRangeAtPosition(editor.selection.active);
  const symbol = range ? document.getText(range) : "";
  const workspaceFolder = vscode.workspace.getWorkspaceFolder(document.uri);
  const explainRoot = workspaceFolder?.uri.fsPath ?? document.fileName;
  const line = editor.selection.active.line + 1;
  const col = editor.selection.active.character + 1;
  const args = [
    "explain",
    explainRoot,
    "--file",
    document.fileName,
    "--line",
    String(line),
    "--col",
    String(col),
    "--format",
    "json",
  ];
  if (symbol.length > 0) {
    args.splice(4, 0, "--symbol", symbol);
  }
  const output = await runNebula(args, workspaceFolder?.uri.fsPath);

  try {
    const parsed = JSON.parse(output) as {
      symbol_matches?: Array<{ detail: string; path: string; line: number; col: number }>;
      variables?: Array<{ function: string; name: string; rep: string; owner: string }>;
      async?: Array<{
        kind: string;
        function: string;
        summary: string;
        allocation: string;
        carried_values?: string[];
      }>;
      diagnostics?: Array<{ code: string; message: string }>;
    };

    const lines: string[] = [];
    if (symbol.length > 0) {
      lines.push(`symbol: ${symbol}`);
    } else {
      lines.push(`cursor: ${document.fileName}:${line}:${col}`);
    }
    for (const match of parsed.symbol_matches ?? []) {
      lines.push(`match: ${match.detail} @ ${match.path}:${match.line}:${match.col}`);
    }
    for (const variable of parsed.variables ?? []) {
      lines.push(
        `var: fn=${variable.function} name=${variable.name} rep=${variable.rep} owner=${variable.owner}`,
      );
    }
    for (const entry of parsed.async ?? []) {
      const carried =
        entry.carried_values && entry.carried_values.length > 0
          ? ` carried=${entry.carried_values.join(",")}`
          : "";
      lines.push(
        `async: kind=${entry.kind} fn=${entry.function} allocation=${entry.allocation} summary=${entry.summary}${carried}`,
      );
    }
    for (const diagnostic of parsed.diagnostics ?? []) {
      lines.push(`diag: ${diagnostic.code} ${diagnostic.message}`);
    }

    const channel = ensureOutputChannel();
    channel.appendLine(lines.join("\n"));
    channel.show(true);
    void vscode.window.showInformationMessage(
      symbol.length > 0 ? `Nebula explain completed for ${symbol}.` : "Nebula explain completed for the current cursor position.",
    );
  } catch (error) {
    ensureOutputChannel().appendLine(String(error));
    ensureOutputChannel().show(true);
    vscode.window.showErrorMessage("Nebula explain returned invalid JSON.");
  }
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
