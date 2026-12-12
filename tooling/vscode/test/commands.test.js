const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { test } = require("node:test");
const { execute, formatSource } = require("../out/commands");

test("executes without a shell and preserves spaces and non-ASCII arguments", async () => {
  const arg = "a b $HOME & 星云";
  const output = await execute(process.execPath, ["-e", "process.stdout.write(process.argv[1])", arg]);
  assert.equal(output.stdout, arg);
  assert.equal(output.stderr, "");
});

test("preserves child exit status and stderr", async () => {
  await assert.rejects(
    execute(process.execPath, ["-e", "console.error('compiler diagnostic'); process.exitCode = 7"]),
    { code: 7, stderr: /compiler diagnostic/ },
  );
  await assert.rejects(execute(path.join(__dirname, "absent-nebula"), []), { code: "ENOENT" });
});

test("cancels active commands and respects pre-cancellation", async () => {
  const controller = new AbortController();
  const pending = execute(process.execPath, ["-e", "setInterval(() => {}, 1000)"], undefined, controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
  await assert.rejects(execute(process.execPath, [], undefined, controller.signal), { name: "AbortError" });
});

test("rejects truncated output", async () => {
  await assert.rejects(execute(process.execPath, ["-e", "process.stdout.write('x'.repeat(1048577))"]),
    { code: "ERR_CHILD_PROCESS_STDIO_MAXBUFFER" });
});

test("concurrent formats use separate directories and clean up on success and failure", async () => {
  const files = new Set();
  async function format(text) {
    return formatSource("folder/main.nb", text, async file => {
      files.add(file);
      assert.equal(path.basename(file), "main.nb");
      assert.equal(await fs.readFile(file, "utf8"), text);
      if (text === "bad") throw new Error("format failed");
      await fs.writeFile(file, text.trim());
    });
  }
  const [first, second] = await Promise.all([format(" a "), format(" b ")]);
  assert.deepEqual([first, second], ["a", "b"]);
  await assert.rejects(format("bad"), /format failed/);
  assert.equal(files.size, 3);
  for (const file of files) {
    await assert.rejects(fs.stat(path.dirname(file)), { code: "ENOENT" });
  }
});
