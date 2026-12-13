const assert = require("node:assert/strict");
const { test } = require("node:test");
const { explainRequest, renderExplanation } = require("../out/explain.js");

const file = "/workspace with spaces/星云/projection.nb";
const prefix = '  print("星云🚀星云") print(';
const request = explainRequest(file, prefix + "missing)", { line: 2, character: prefix.length }, "missing");

test("explain passes the source file and converts a UTF-16 cursor to a one-based byte column", () => {
  assert.deepEqual(request.args, [
    "explain", file, "--file", file, "--symbol", "missing", "--line", "3", "--col", "35", "--format", "json",
  ]);
  const plain = explainRequest(file, "fn main()", { line: 0, character: 0 }, "");
  assert.equal(plain.col, 1);
  assert.equal(plain.line, 1);
  assert.equal(plain.args.includes("--symbol"), false);
  assert.equal(explainRequest(file, "e\u0301", { line: 1, character: 2 }, "").col, 4);
});

test("explain rejects out-of-line offsets and split surrogate pairs", () => {
  for (const character of [-1, 0.5, 1, 3]) {
    assert.throws(() => explainRequest(file, "🚀", { line: 0, character }, ""), RangeError);
  }
  assert.equal(explainRequest(file, "🚀", { line: 0, character: 2 }, "").col, 5);
});

function report() {
  return {
    schema_version: 1,
    query: { line: 3, col: 35, symbol: "missing" },
    symbol_matches: [], variables: [], async: [], transport: [],
    diagnostics: [{ code: "NBL-T050", message: "unknown name: missing" }],
  };
}

test("empty and populated explain sections retain their different meanings", () => {
  const data = report();
  assert.deepEqual(renderExplanation(JSON.stringify(data), request), ["diag NBL-T050 unknown name: missing"]);
  data.diagnostics = [];
  assert.deepEqual(renderExplanation(JSON.stringify(data), request), []);
  data.symbol_matches.push({ detail: "fn worker", path: file, line: 2, col: 9 });
  data.variables.push({ function: "worker", name: "x", rep: "Stack", owner: "Unique" });
  data.async.push({ kind: "await", function: "worker", summary: "ready", allocation: "stack", carried_values: ["x"] });
  data.transport.push({ surface: "http", function: "worker", summary: "connected" });
  const lines = renderExplanation(JSON.stringify(data), request);
  assert.equal(lines.length, 4);
  assert.ok(lines[0].endsWith(file + ":2:9"));
  assert.match(lines[1], /name=x rep=Stack owner=Unique/);
  assert.match(lines[2], /carried=x$/);
  assert.match(lines[3], /http fn=worker connected/);
});

test("malformed, incomplete and mismatched explain results cannot report success", () => {
  assert.throws(() => renderExplanation("{", request), SyntaxError);
  for (const value of [null, [], {}, ...[
    { schema_version: 2 }, { query: { ...report().query, col: 25 } }, { variables: null },
    { diagnostics: undefined }, { diagnostics: [{ code: 12, message: "bad" }] },
    { async: [{ carried_values: [null] }] }, { transport: [false] },
    { symbol_matches: [{ detail: "name", path: file, line: 0, col: 1 }] },
  ].map(patch => ({ ...report(), ...patch }))]) {
    assert.throws(() => renderExplanation(JSON.stringify(value), request), TypeError);
  }
});
