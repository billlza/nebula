import { execFile } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { promisify } from "node:util";

const invoke = promisify(execFile);

export async function execute(
  executable: string,
  args: readonly string[],
  cwd?: string,
  signal?: AbortSignal,
): Promise<{ stdout: string; stderr: string }> {
  signal?.throwIfAborted();
  const task = invoke(executable, args, {
    cwd,
    signal,
    encoding: "utf8",
    timeout: 30_000,
    maxBuffer: 1024 * 1024,
    killSignal: "SIGKILL",
    windowsHide: true,
  });
  task.child.stdin?.end();
  return task;
}

export async function formatSource(
  fileName: string,
  text: string,
  format: (file: string) => Promise<void>,
): Promise<string> {
  const root = await mkdtemp(join(tmpdir(), "nebula-vscode-"));
  try {
    const file = join(root, basename(fileName || "document.nb"));
    await writeFile(file, text, { encoding: "utf8", flag: "wx" });
    await format(file);
    return await readFile(file, "utf8");
  } finally {
    await rm(root, { recursive: true, force: true });
  }
}
