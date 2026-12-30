# Minimum and maximum from the command line

[range.nb](range.nb) reads signed 64-bit JSON integers, stores them in a vector
and prints the count and both extremes. Build the hosted program from the
repository root.

```sh
build/nebula build examples/parallel_range/range.nb --mode release -o build/range
build/range 9 -4 0 11
```

```json
{"count":4,"min":-4,"max":11}
```

With no arguments the program prints usage and exits with status 2.
A malformed, non-integer or out-of-range argument produces a JSON error
with its one-based position and status 1. No partial result is printed.

The two [scoped workers](../../spec/scoped_borrows.md#borrow-across-a-native-thread)
read the same [vector](../../spec/vectors.md) through shared references. The first
writes a separate minimum result. The calling thread finds the maximum.
The parent waits for both and propagates any failed read. Each pass visits
every element and has constant auxiliary storage. This example demonstrates
the borrowing contract. For small inputs a single pass avoids thread startup.
