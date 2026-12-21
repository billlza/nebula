# Pinned element references

The hosted C++ backend provides experimental `std::pin` operations. An
owner holds a fixed snapshot of a vector and a private pointer to one
element. The program chooses the element at run time. A
[self-relative field](self_references.md) instead follows its declared
field path on each access.

```nebula
import std::pin
import std::result
import std::vec

fn ints() -> Vec<Int> { return Vec() }

fn choose(i: Int) -> Result<Pinned<Int>, String> {
  let values = ints()
  push(values, 10)
  push(values, 20)
  return pin_at(values, i)
}

fn main() -> Void {
  match choose(1) {
    Ok(owner) => {
      let copy = owner
      pin_write(owner, 42)
      expect_eq(pin_read(copy), 20)
      expect_eq(pin_read(owner), 42)
      match pin_select(owner, 0) {
        Ok(_) => { expect_eq(pin_read(owner), 10) }
        Err(why) => { panic(why) }
      }
    }
    Err(why) => { panic(why) }
  }
}
```

## Operations

| Direct call | Result | Effect |
| --- | --- | --- |
| `pin_at(ref shared values: Vec<T>, index: Int)` | `Result<Pinned<T>, String>` | Copy all elements and select one slot. |
| `pin_read(ref shared owner: Pinned<T>)` | `T` | Return a value copy of the selected element. |
| `pin_write(ref owner: Pinned<T>, value: T)` | `Void` | Replace the contents of the selected slot in place. |
| `pin_select(ref owner: Pinned<T>, index: Int)` | `Result<Void, String>` | Point to an existing slot in this snapshot. |

Both indexed operations check `0 <= index < length` before using the
index. Failure returns `Err("pin: index out of range")` and leaves all
data and any previous selection intact. An empty vector has no valid
index. Growing, changing or dropping the original vector after
`pin_at` cannot affect the snapshot.

Each operation takes a rooted first argument. The [loan rules](lifetimes.md)
apply to the whole owner. A shared loan allows reads. Changing the
selection or writing an element requires exclusive access. Compute a new
value in a separate statement before passing the same owner to
`pin_write`. No operation returns a loan, address or handle to a slot.

## Address and ownership

The [runtime](../runtime/pinned.hpp) keeps a private heap block with a
fixed array of real objects, including individual `Bool` objects. The
block stores a typed pointer into that array. Reads and writes dereference
the pointer. Reselecting a slot preserves all slot addresses and values.

- A native move transfers the block, preserving the selected address.
  Returning a local owner by move and relocating a container of owners
  preserve that address. Native access after a move raises a logic error.
  The moved-from wrapper can be destroyed or assigned a valid owner.
- An ordinary value copy duplicates the slots and binds the new pointer
  to the corresponding slot in the copy. This includes passing a value
  that the caller continues to use. Replacing or dropping an owner ends
  the lifetime of its old block. Explicitly [shared outer
  storage](ownership_model.md) follows the usual alias rules.
- The guarantee covers the element object itself. Replacing a string
  can change the address of its character buffer. Construction and copying
  take work proportional to the stored values. Moves and reselection
  require no element copies.

## Checks and limits

Elements can be scalars, strings and owned records or enums whose whole
layout admits independent value copies. Empty enum tags carry no object.
`Void` elements, borrowed records, callbacks, asynchronous handles, dynamic
receivers, nested pinned owners and opaque resources are excluded.
Unrecognized standard-library layouts also fail the ownership check.
Requirements propagate through generic arguments, fields, signatures and
enum constructors, including branches that create no owner.

`NBL-T135` rejects direct construction. `NBL-T160` requires a direct
operation call. `NBL-T270` rejects an unsupported element and `NBL-T271`
rejects a pinned owner anywhere in an external declaration, including a
callback signature. Scalar C exports retain `NBL-T131`. Private fields
and incompatible arguments use the ordinary field and type diagnostics.

The supported address is always a slot owned by this snapshot. Arbitrary
numeric addresses, references into unrelated allocations, resizing the
snapshot, native ABI transport and freestanding execution are outside
this experiment.

`CHK-600` through `CHK-619` cover rejected programs in both check profiles.
`RUN-330` through `RUN-339` exercise [transfer](../tests/fixtures/pinned/transfer.nb),
[bounds](../tests/fixtures/pinned/bounds.nb), [Boolean storage](../tests/fixtures/pinned/bool.nb),
[generic layouts](../tests/fixtures/pinned/generic.nb), loans and placement.
The [native test](../tests/cpp/runtime_pinned_test.cpp) compares actual
element copy-source and assignment addresses across moves, container
growth, writes, reselection and independent copies.
