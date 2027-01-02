# Quote a shipment from an import-free module

Build the [shipping rule](shipping.nb) with the experimental
[WebAssembly backend](../../spec/wasm.md). The command-line client reads
kilometres, grams and either `standard` or `express`. It prints the fee in cents.

```sh
build/nebula build examples/wasm_shipping/shipping.nb --emit wasm -o build/shipping.wasm
node examples/wasm_shipping/quote.mjs build/shipping.wasm 42 750 express
```

The example prints `1050`. The tariff below is illustrative.

| Distance | Base fee | Express supplement |
| --- | ---: | ---: |
| 0–10 km | 150 cents up to 500 g, then 250 cents | 200 cents |
| 11–40 km | 400 cents | 200 cents |
| Over 40 km | 650 cents | 400 cents |

The client checks the signed 64-bit input limits before calling Wasm.
A parcel must weigh 1–20,000 grams. The client exits with an error for
invalid inputs. Callers of the module itself should handle a return of
`-1` for negative distance or invalid weight. An invalid Boolean traps.

Only `quote` is exported. `Zone` stays inside the module. The guard for the
light-parcel fee runs only after the local zone has matched.
