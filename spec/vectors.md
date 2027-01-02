# Checked vectors

The hosted standard library provides `std::vec`. Import `std::result` to
name `Result` and match its alternatives. Supply the element type through
the enclosing return type when constructing an empty vector.

```nebula
import std::result
import std::vec

fn ints() -> Vec<Int> { return Vec() }

fn first(ref shared values: Vec<Int>) -> Result<Int, String> {
  return at(values, 0)
}

fn main() {
  let values = ints()
  push(values, 0)
  match first(values) {
    Ok(n) => { expect_eq(n, 0) }
    Err(why) => { panic(why) }
  }
}
```

| Call | Access to v | Result |
| --- | --- | --- |
| `len(v)` | Shared | Number of elements as `Int` |
| `is_empty(v)` | Shared | Whether the length is zero |
| `at(v, index)` | Shared | `Result<T, String>` with an owned copy on success |
| `get_or(v, index, fallback)` | Shared | Element copy or the caller's explicit fallback |
| `slice(v, start, end)` | Shared | `Result<Vec<T>, String>` with an owned copy of the half-open interval |
| `push(v, value)` | Exclusive | Append one element and return `Void` |
| `set_at(v, index, value)` | Exclusive | `Result<Void, String>` after replacing an existing element |
| `pop(v)` | Exclusive | `Result<T, String>` with the removed last element |

Indices start at zero. Negative indices and indices at or above the length
produce `Err("vector index out of bounds")` for `at` and `set_at`. Popping
an empty vector produces `Err("cannot pop an empty vector")`. Both failed
mutations leave the vector unchanged. Capacity and allocation failures
follow the host runtime's allocation policy. These bounds checks cannot
guarantee a successful allocation.

In `let value = at(v, i)?`, a failed read returns the same owned error
string from the enclosing function. The hosted compiler defers constructing
that string until the error branch. It evaluates the index exactly once.
Storing the call result first preserves the ordinary `Result<T, String>`
representation.

For `slice`, the bounds must satisfy `0 <= start <= end <= len(v)`. Both
`slice(v, 0, 0)` and `slice(v, len(v), len(v))` succeed with an empty vector.
Invalid bounds return `Err("invalid vector range")` before allocation or
index conversion. No index is clipped. The caller pays for copying the
selected elements. Mutating the returned vector cannot resize the source
or write into its slots. Take the slice before starting a threaded join.

A vector owns its buffer. Copies, including nested vectors, own independent
buffers. A successful read keeps its value across subsequent writes, growth
and removal. No operation exposes an interior pointer or packed Boolean
proxy. Indexing takes constant time plus the element copy. Appending is
amortized constant time for fixed-cost elements.

The compiler checks the storage layout through generic calls, fields and
enum variants. Scalars, strings and copyable user records and enums are
supported. Nested vectors and [pinned snapshots](pinned_references.md)
must satisfy their own storage rules. Unsupported elements include explicit
`Void` storage, callable values, borrowed records, futures, tasks and
unverified native handles. Previously unchecked uses can now report
`NBL-T273` before hosted compilation. The operations require direct calls.

While a reader holds a loan, writes through aliases of the same allocation
are rejected. See [parallel range](../examples/parallel_range/README.md)
for checked reads across two scoped workers. The worker subset only accepts
vectors with scalar or string elements through shared parameters. General
vector mutation and ownership transfer across threads are outside this subset.
