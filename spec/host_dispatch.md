# Open dispatch from a C host

The hosted C++23 backend has an experimental adapter for separately compiled
providers. A Nebula library can consume an interface with **no local
implementation**. The host supplies an object and callbacks at each call.
The compiler and library need no registry of provider types. The host controls
linking, loading and replacement of trusted native code.

## Working example

Save the consumer as `scale.nb`.

```nebula
@host_interface
interface Scale<T> {
  fn apply(receiver: T, input: Int) -> Int
}

@host_export
fn twice(op: dyn<Scale>, input: Int) -> Int {
  return op.apply(op.apply(input))
}
```

The following `host.c` uses a stack object whose lifetime covers this synchronous
example. Its counters check that two method calls share one retained reference.

```c
#include "scale.h"

typedef struct Factor {
  int references;
  int64_t value;
} Factor;

static bool hold(void *object) {
  ++((Factor *)object)->references;
  return true;
}

static void drop(void *object) {
  --((Factor *)object)->references;
}

static int64_t multiply(void *object, int64_t input) {
  return ((Factor *)object)->value * input;
}

int main(void) {
  Factor factor = {0, 3};
  const nbl_host_scale_scale_Scale_v1 methods = {hold, drop, multiply};
  const nbl_host_provider_v1 provider =
      nbl_host_scale_scale_Scale_provide_v1(&factor, &methods);
  int64_t result = 0;
  if (nbl_dispatch_scale_scale_twice_v1(&provider, 4, &result) != NBL_HOST_OK)
    return 1;
  return result == 36 && factor.references == 0 ? 0 : 2;
}
```

```sh
nebula build scale.nb --emit staticlib --out-dir out
clang -std=c11 -Iout -c host.c -o host.o
clang++ host.o out/libscale.a -o host
./host
```

[ABI-040](../tests/cases/abi/ABI-040-host-providers/verify.py) builds a C11 host
once, then builds a different shared provider and runs the unchanged executable
with it. The two [providers](../tests/cases/abi/ABI-040-host-providers/callbacks.h)
supply different price calculations. An incompatible third provider changes
the return type of an unused method while preserving the byte width of the table.

## Source rules

- `@host_interface` marks an interface with one type parameter `T`. Every
  requirement takes a by-value `T` first and is safe and synchronous. Remaining
  arguments and results are `Int`, `Float` or `Bool` by default. Only results may
  be `Void`. The optional `@host_utf8` marker also permits `String`.
  All requirements are checked at declaration, including unused methods.
- `@host_export` marks a defined, synchronous, non-generic top-level function.
  It takes a by-value `dyn<I>` first for a marked interface `I`, then the same
  default scalar subset. A separate `@host_utf8` on this function also permits
  `String`. It cannot be `main`, carry any other annotation, or declare borrows,
  lifetimes or constraints. Only root package adapters are published by
  `--emit staticlib` and `--emit sharedlib`.
- Local `impl` blocks can coexist with an external provider. Normal
  [static specialization](interfaces.md) and [dynamic packing](dynamic_interfaces.md)
  still require explicit local evidence. The compiler adds one private variant
  to a used host interface. Its typed methods pair a shared owner with each
  function pointer. Copies share one control block without per-method heap
  allocations. Dispatch selects an ordinary implementation or calls through
  a typed pointer. The adapter applies the existing native callback restriction
  (`NBL-T143`) to the compilation. Native imports and ordinary
  `@export @abi_c` functions still cannot carry `dyn` values.
- System and no-std profiles reject a host declaration (`NBL-T197`). Host method
  and consumer signature errors use `NBL-T220` and `NBL-T221`. A misplaced
  marker uses `NBL-T222`. Ordinary interface and borrow checks still apply.
  See `CHK-460` through `CHK-462` and `RUN-240`.

## Ownership and errors

Use the generated header with a matching platform C ABI, default layout and
calling convention. Keep the provider descriptor, object, key and table valid
through binding. Every pointer must be valid for its stated type and size.
The checks detect contract mismatches. They cannot authenticate code, verify
arbitrary addresses or check a provider's behavior.

The adapter validates and copies every callback before invoking `retain(object)`.
On success all Nebula copies, including closure captures, share the same object
and retain one provider reference. Host state changes are visible to every copy.
The last copy releases that reference exactly once via `release(object)`.
Keep the object and provider code available until release. Work retained by
the consumer may outlive the call. The caller must synchronize shared access
and keep the consumer library loaded until that work finishes. No native
callback may unwind or perform a nonlocal jump through the adapter.

The generated call helper returns `int32_t`. For a non-void result, pass
a writable output pointer after the arguments. Only success writes
the result. A failure does not roll back earlier application side effects.

| Status | Meaning |
| --- | --- |
| `NBL_HOST_OK` (0) | The consumer returned normally |
| `NBL_HOST_ABI_MISMATCH` (1) | Incompatible version, identity, signature or size |
| `NBL_HOST_INVALID_ARGUMENT` (2) | Missing descriptor, object, callback table, callback or required output, missing data for a nonempty string, or a nonempty result slot |
| `NBL_HOST_RETAIN_FAILED` (3) | The provider declined retention. No method or release is called |
| `NBL_HOST_PANIC` (4) | A user panic reached the adapter under `--panic unwind` |
| `NBL_HOST_ALLOCATION_FAILED` (5) | Allocation raised `std::bad_alloc`, including during input copies before retention |
| `NBL_HOST_INVALID_UTF8` (6) | Malformed UTF-8 entering or leaving Nebula |
| `NBL_HOST_UTF8_TOO_LONG` (7) | A string exceeds the byte limit |
| `NBL_HOST_PROVIDER_FAILED` (8) | A provider returning `String` returned false, omitted delivery or wrote twice |

Abort and trap policies remain terminal. The entry is non-unwinding. Other
escaping exceptions terminate the process. Represent domain errors in the
agreed result. Statuses 6 through 8 appear only in headers using strings.

## Opting into UTF-8

This experimental v1 extension applies to each boundary independently. A
scalar adapter can call an interface with string methods and a string adapter
can call a scalar interface. A declaration without the marker keeps its
original restrictions. The ordinary `@export @abi_c` rules are unchanged.

```nebula
@host_interface @host_utf8
interface Labels<T> {
  fn transform(item: T, input: String) -> String
}

@host_export @host_utf8
fn format(item: dyn<Labels>, input: String) -> String {
  return item.transform(input)
}
```

Every string argument is a borrowed `nbl_host_utf8_view_v1` passed by value.
Its `size` counts bytes, including embedded zeros. A terminator is unnecessary.
A null `data` pointer is valid only at size zero. Each string crossing the
boundary is limited to `NBL_HOST_UTF8_LIMIT` (16 MiB). The adapter validates
length before accessing bytes and validates UTF-8 in both directions, including
strings constructed inside Nebula. Keep the input bytes stable during the read.
Consumer inputs are copied before `retain`. A provider may read callback inputs
only during the callback.

A provider method returning `String` has C result `bool` and a final
`nbl_host_utf8_sink_v1` argument. To succeed it calls `write` with the supplied
context exactly once, synchronously, and returns true. The adapter copies the
bytes before `write` returns. Pass the result of `write` back to the adapter.
Keep the sink and its context on the calling thread and never retain them. A
failed write remains an error even if the provider later reports success.

```c
static bool echo(void *object, nbl_host_utf8_view_v1 input, nbl_host_utf8_sink_v1 sink) {
  (void)object;
  return sink.write(sink.context, input);
}
```

For a consumer returning `String`, pass a zero-initialized
`nbl_host_utf8_result_v1` output. Success transfers one independent value to
the caller, including for an empty string. The view remains valid across later
calls and after provider release. Never duplicate the owner or free the bytes
directly. Call `nbl_host_utf8_drop_v1(&result)` before reusing the slot or
unloading the consumer library. It clears the slot and invokes the deleter
from the allocating library. Dropping the cleared slot again has no effect.
Errors leave the slot unchanged. An occupied slot fails before retention.

[ABI-060](../tests/cases/abi/ABI-060-host-utf8/host.cpp) exercises the C11
[provider](../tests/cases/abi/ABI-060-host-utf8/provider.c) from C++20,
including a provider with temporary output storage. [ABI-061](../tests/cases/abi/ABI-061-host-utf8-binding/client.c)
checks C11 ownership and stale signatures against a shared library.
`CHK-520` and `RUN-270` cover source restrictions and local dispatch.

[ABI-050](host_abi_compatibility.md) exercises historical scalar callers,
providers and adapters in both directions. The earlier scalar interface
does not need to enable text handling.

## Version 1 binding

This protocol has its own symbols, separate from the [scalar v1 table](interop_c_abi.md).
An identity consists of the package, module and local name, each using the
scalar table's byte encoding and joined with underscores. Keep all three
components even when two adjacent names match.

- For interface identity `I`, the generated `nbl_host_I_v1` starts with
  `bool (*retain)(void *)` and `void (*release)(void *)`. A field
  `call_M` for each encoded method name follows in original-name sort order.
  Each callback gets the object pointer before its declared arguments.
  `nbl_host_I_provide_v1` constructs the fixed `nbl_host_provider_v1` descriptor
  with its byte size, version, key pointer and length, table address and byte
  width, and object pointer.
- For consumer identity `F`, `nbl_dispatch_F_v1` asks `nbl_dispatch_F_lookup_v1`
  for the typed entry using version 1, the exact key and length, and the size of
  its function pointer. The helper copies the returned slot with `memcpy`.
  A missing or incompatible slot fails before retention.
- Type codes are `i64`, `f64`, `bool`, optional `utf8` and result-only `void`.
  The position of `utf8` distinguishes an argument view, a provider sink and
  an owned consumer result. The existing scalar signatures, envelope and
  lookup version are unchanged. The scale example's provider key is
  `scale_scale_Scale{call_apply(i64)->i64;}`. Its consumer key
  is `scale_scale_twice:scale_scale_Scale{call_apply(i64)->i64;}(i64)->i64`.
  Lengths exclude the trailing null. Parameter names and declaration order may
  change. Adding, dropping or changing any requirement needs a matching provider
  and consumer header.

[ABI-041](../tests/cases/abi/ABI-041-host-adapter-compatibility/case.toml)
checks a C++ host against reordered and incompatible signatures alongside
ordinary v1 calls. [ABI-042](../tests/cases/abi/ABI-042-host-package-scope/case.toml)
checks dependency visibility, closure capture and a root shared library.
