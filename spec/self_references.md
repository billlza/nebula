# Self-relative field references

The hosted source compiler supports experimental views of storage owned by
the same struct. This feature has no separate runtime representation or
stable external ABI.

```nebula
struct Data { id: Int }
struct Packet {
  data: Data
  ref view: Int = self.data.id
  ref shared inspect: Int = self.data.id
}

fn packet(n: Int) -> Packet {
  let p = Packet(Data(n))
  p.view += 1
  return p
}

fn main() -> Void {
  let a = packet(40)
  let b = a
  b.view = 42
  expect_eq(a.inspect, 41)
  expect_eq(b.data.id, 42)
}
```

For an element chosen at run time, see [pinned element references](pinned_references.md).
A pinned block keeps a private pointer while a self-relative field resolves
its declared path on the current receiver.

## Declaration and storage

A view has a name, a type and a fixed path starting with `self.`. Every
segment must be a field name. Calls, indexes, computed expressions and
other roots are rejected. Each path must end at stored data. A view can
name a later field or another view, including a view on a nested struct.
Type checking substitutes generic arguments at every segment and compares
the resulting type with the declared type, including package and module
identity. A type parameter can be the target of a view. Selecting a field
on an unconstrained type parameter is an error.

Constructors take only the stored fields in declaration order. Patterns
likewise use stored field names. Reading a view on a temporary evaluates
its receiver once and produces a value. Borrowing requires a rooted place.

The checker replaces a view with the path to the actual field on its
receiver. Only stored fields reach the backend as struct members. A move,
return, ordinary value copy or replacement of an enclosing field needs no
pointer repair. Two handles to an explicitly shared allocation continue to
observe the same data under the [ownership rules](ownership_model.md).
Assigning to a view writes its target. It cannot retarget the declaration.

## Permissions and lifetime

View declarations reserve no storage and hold no outstanding loan. A
mutable and a shared view may name the same field. Each access uses the
ordinary [borrow checks](lifetimes.md) at the resolved path.

- `ref shared` permits reading and shared reborrowing. Writing through that
  view or a descendant, passing it to a mutable receiver or argument,
  storing it in an exclusive reference field, and returning it as an
  exclusive loan are errors. A mutable view cannot upgrade a shared path.
- `let ref`, borrowed results, captures and [async calls](scoped_borrows.md)
  protect the actual field and overlapping ancestors through their normal
  lifetimes. Returning a reference into a local owner is rejected.
- A read of `p.data.id` checks that complete path once. It can coexist with
  an exclusive loan of `p.data.tag`. A loan of `p.data` or of a view
  targeting `p.data.id` still conflicts. This also applies to ordinary
  field reads and avoids duplicate diagnostics on intermediate receivers.

A self-referencing owner cannot declare external lifetime channels. Its
storage excludes borrowed records, callables, tasks, futures and `Void`
fields, including through nested layouts or generic construction. An empty
enum tag has no stored payload. A separate borrowed record may borrow a
view using its ordinary lifetime contract.

## Diagnostics and limits

| Code | Rejected operation |
| --- | --- |
| NBL-T240 | Duplicate field name in a self-referencing struct |
| NBL-T241 | Declared and resolved target types differ |
| NBL-T242 | Unsupported storage, lifetime channel or type argument |
| NBL-T243 | A view depends on a cycle |
| NBL-T244 | Write or exclusive borrow through a shared view |
| NBL-T245 | Projection exceeds the type or storage path budget |
| NBL-T246 | Pattern names a view instead of a stored field |

A normalized path may contain at most 128 segments and 65,536 bytes,
including separators. Each declaration uses the existing projected-type
budget of 65,536 nodes and 512 levels. Unknown fields and non-struct
receivers retain NBL-T080 and NBL-T081. Overlapping aliases use the
ordinary statement and cross-statement diagnostics.

`CHK-540` through `CHK-559` exercise declaration checks, permissions, alias
conflicts, type expansion and formatting. `RUN-300` through `RUN-309` cover
[transfers](../tests/fixtures/self_views/transfer.nb),
[generic chains](../tests/fixtures/self_views/generic.nb),
[async borrowing](../tests/fixtures/self_views/async.nb) and
[qualified calls](../tests/fixtures/self_views/app/src/main.nb).
