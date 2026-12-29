import { readFile } from "node:fs/promises";

const [path, count, cents, membership] = process.argv.slice(2);
const max = (1n << 63n) - 1n;
function amount(text) {
  if (!/^[0-9]{1,19}$/.test(text) || BigInt(text) > max) {
    throw new RangeError("expected a nonnegative signed 64-bit integer");
  }
  return BigInt(text);
}

if (process.argv.length !== 6 || !["regular", "member"].includes(membership)) {
  console.error("usage: node price.mjs MODULE COUNT UNIT_CENTS regular|member");
  process.exitCode = 2;
} else {
  const { instance } = await WebAssembly.instantiate(await readFile(path));
  const due = instance.exports.amount_due(amount(count), amount(cents), Number(membership === "member"));
  console.log(due.toString());
}
