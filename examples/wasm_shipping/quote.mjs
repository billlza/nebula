import { readFile } from "node:fs/promises";

function integer(value, minimum, maximum) {
  if (!/^[0-9]{1,19}$/.test(value)) throw new RangeError("expected an unsigned decimal integer");
  const result = BigInt(value);
  if (result < minimum || result > maximum) throw new RangeError("outside the shipping tariff");
  return result;
}

async function main([file, distance, weight, service, ...extra]) {
  if (extra.length || !["standard", "express"].includes(service)) {
    throw new Error("usage: node quote.mjs MODULE KM GRAMS standard|express");
  }
  const km = integer(distance, 0n, (1n << 63n) - 1n);
  const grams = integer(weight, 1n, 20000n);
  const { instance } = await WebAssembly.instantiate(await readFile(file));
  const fee = instance.exports.quote(km, grams, Number(service === "express"));
  if (fee < 0n) throw new RangeError("outside the shipping tariff");
  console.log(fee.toString());
}

main(process.argv.slice(2)).catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
