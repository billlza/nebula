# Minimum and maximum from the command line

[range.nb](range.nb) reads signed 64-bit JSON integers and prints the count
and both extremes. Build the hosted program from the repository root.

```sh
build/nebula build examples/parallel_range/range.nb --mode release -o build/range
build/range 9 -4 0 11
```

```json
{"count":4,"min":-4,"max":11}
```

Use `--slice start end` to select a zero-based interval. The start is included
and the end is excluded. Both workers read the same owned copy.

```sh
build/range --slice 1 4 1000 21 30 9 -1000
```

```json
{"count":3,"min":9,"max":30}
```

Missing arguments produce usage and exit status 2. Malformed or out-of-range
integers produce a JSON error with the one-based argument position and status
1, including numbers outside the selected interval. Invalid bounds or an empty
selection also return status 1. No partial result is printed.

The two [scoped workers](../../spec/scoped_borrows.md#borrow-across-a-native-thread)
read the [vector](../../spec/vectors.md) through shared references. The first
finds the minimum and the second finds the maximum. The parent calls
`await join_pair(lower, upper)` and checks the two results in argument order.
Each pass visits every selected element using constant auxiliary storage.
For small inputs a single pass avoids thread startup.
