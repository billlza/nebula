// Execute the actual modules in a standard WebAssembly engine. The driver
// supplies no imported functions and deliberately has no native compiler.
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const work = mkdtempSync(join(tmpdir(), "nebula-wasm-"));
const compiler = resolve(process.argv[2] ?? "build/nebula");
const env = { ...process.env, CXX: join(work, "absent"), CC: join(work, "absent") };

function compile(source, stem) {
  const target = join(work, stem + ".wasm");
  execFileSync(compiler, ["build", source, "--emit", "wasm", "--warnings-as-errors", "-o", target],
    { env, timeout: 15000, stdio: "inherit" });
  const module = new WebAssembly.Module(readFileSync(target));
  assert.deepEqual(WebAssembly.Module.imports(module), []);
  return new WebAssembly.Instance(module).exports;
}

const min = -(1n << 63n);
const max = (1n << 63n) - 1n;
function checkIntegers(f) {
  const pairs = [min, min + 1n, -100n, -2n, -1n, 0n, 1n, 2n, 64n, max - 1n, max];
  const ops = {
    add: (a, b) => a + b, sub: (a, b) => a - b, mul: (a, b) => a * b,
    div: (a, b) => a / b, rem: (a, b) => a % b,
  };
  for (const [name, calculate] of Object.entries(ops)) {
    for (const a of pairs) for (const b of pairs) {
      const invoke = () => f[name](a, b);
      const division = name === "div" || name === "rem";
      if (division && (b === 0n || (a === min && b === -1n))) {
        assert.throws(invoke, WebAssembly.RuntimeError);
        continue;
      }
      const value = calculate(a, b);
      if (value < min || value > max) assert.throws(invoke, WebAssembly.RuntimeError);
      else assert.equal(invoke(), value);
    }
  }
}

function checkMatches() {
  const m = compile("tests/wasm/match.nb", "match");
  // Neither a failed pattern nor a previously selected arm may run a guard.
  assert.equal(m.guarded(0n, 0n), 0n);
  assert.equal(m.guarded(2n, 0n), 43n);
  assert.throws(() => m.guarded(1n, 0n), WebAssembly.RuntimeError);
  assert.equal(m.guarded(1n, 5n), 42n);
  assert.equal(m.guarded(1n, 1n), 41n);
  assert.equal(m.mixed(1, 1.5, 0.5), 1.5);
  assert.equal(m.mixed(1, 0.5, 1.5), 1.5);
  assert.equal(m.mixed(0, -1.5, 0.5), -1);
  assert.equal(m.selected(0n, 0n), 1);
  assert.equal(m.selected(1n, 0n), 0);
  assert.equal(m.selected(4n, 2n), 1);
  assert.equal(m.selected(1n, 3n), 0);
  for (let n = 0n; n <= 128n; ++n) {
    assert.equal(m.tally(n), n / 3n * 5n + (n % 3n === 2n ? 2n : 0n));
  }
}

function checkShipping() {
  const shipping = compile("examples/wasm_shipping/shipping.nb", "shipping");
  assert.deepEqual(Object.keys(shipping), ["quote"]);
  for (const km of [-1n, 0n, 10n, 11n, 40n, 41n, max]) {
    for (const grams of [-1n, 0n, 1n, 500n, 501n, 20000n, 20001n]) {
      for (const express of [0, 1]) {
        const rate = km > 40n ? 650n : km > 10n ? 400n : grams > 500n ? 250n : 150n;
        const rush = express ? (km > 40n ? 400n : 200n) : 0n;
        const invalid = km < 0n || grams <= 0n || grams > 20000n;
        assert.equal(shipping.quote(km, grams, express), invalid ? -1n : rate + rush);
      }
    }
  }
  assert.throws(() => shipping.quote(2n, 300n, 2), WebAssembly.RuntimeError);
  const script = "examples/wasm_shipping/quote.mjs";
  const run = (...args) => spawnSync(process.execPath, [script, join(work, "shipping.wasm"), ...args],
    { env, encoding: "utf8", timeout: 15000 });
  const valid = run("42", "750", "express");
  assert.equal(valid.status, 0, valid.stderr);
  assert.equal(valid.stdout.trim(), "1050");
  for (const args of [["0", "0", "standard"], ["42", "750", "other"], [(max+1n).toString(), "1", "standard"]]) {
    const bad = run(...args);
    assert.equal(bad.status, 1);
    assert.equal(bad.stdout, "");
    assert.match(bad.stderr, /usage:|outside the shipping tariff/);
  }
}

try {
  checkMatches();
  checkShipping();
  const price = compile("examples/wasm_pricing/pricing.nb", "price");
  assert.deepEqual(Object.keys(price), ["amount_due"]);
  assert.equal(price.amount_due(3n, 5000n, 1), 13500n);
  assert.equal(price.amount_due(3n, 5000n, 0), 15000n);
  assert.equal(price.amount_due(1n, 9999n, 1), 9999n);
  for (const value of [2, -1]) {
    assert.throws(() => price.amount_due(1n, 10000n, value), WebAssembly.RuntimeError);
  }
  const f = compile("tests/wasm/scalars.nb", "scalars");
  checkIntegers(f);
  assert.equal(f.safe(0n), 1);
  assert.equal(f.safe(-1n), 0);
  assert.equal(f.safe(7n), 1);
  assert.equal(f.safe(8n), 0);
  assert.equal(f.ping(), undefined);
  assert.equal(f.scale(-2, 3), 0.5);
  assert.equal(f.scale(3, 2), 6);
  assert.equal(f.sum(4n), 8n);
  assert.equal(f.sum(100n), 18n);
  assert.equal(f.gcd(462n, 1071n), 21n);
  console.log("WebAssembly execution passed, including 605 checked arithmetic combinations");
} finally {
  rmSync(work, { recursive: true });
}
