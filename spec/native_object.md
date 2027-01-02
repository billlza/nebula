# Experimental x86-64 object emission

The installed compiler can turn a closed, checked scalar program into an ELF64
relocatable object without generating C++ or running an assembler, compiler or
linker. To compile the two [UniverseOS guest](../docs/universeos/x86_64_guest.md)
programs separately from a repository checkout, use a fresh output directory.

```sh
for name in kernel task; do
  build/nebula build "boot/uos-x86_64-limine-v1/smoke/$name.nb" \
    --emit native-object --target x86_64-unknown-none --panic trap \
    --mode release --warnings-as-errors --out-dir build/guest || exit 1
done
```

The outputs are `kernel.native.o` and `task.native.o`. The two entries belong
to separate images. The supervisor and the user image each require their own
link step and startup code. Calling the privileged payload as a hosted function
is invalid.

## Source and machine contract

- Both object emitters use the same type, region, representation, ownership,
  reachability and [scalar ABI](language_reference.md#freestanding-scalar-exports)
  checks. Supply one `@entry` function taking no arguments and returning `Void`.
  Up to 64 `@export @abi_c` functions may expose scalar operations.
- Each reachable function takes up to six `Int` or `Bool` values and returns
  `Int`, `Bool` or `Void`. Direct calls evaluate arguments once, left to right.
  There are no heap allocations, external calls, reference parameters, host
  packages or bundled standard library imports.
- Integer arithmetic is signed and checked. Overflow, zero divisors,
  `INT64_MIN / -1` and the corresponding remainder trap with `ud2`.
  Logical operators short-circuit. Literal indexing returns -1 exactly at
  the byte length and traps outside the closed range.
- [Target operations](language_reference.md#experimental-freestanding-byte-operations)
  retain their operand and `unsafe` checks. Word loads and stores check alignment.
  Only the caller and the MMU can establish that the address is mapped, live and
  permitted. The compiler cannot prove the safety of arbitrary address values.
- The emitter uses the integer registers and stack alignment of the
  [x86-64 System V ABI](https://gitlab.com/x86-psABIs/x86-64-ABI), with no red
  zone. It rejects recursion and any generated call chain exceeding 4096 bytes
  including saved frame pointers and return addresses. Callers must separately
  budget for the adapter, interrupts and other code. The payload entry traps
  if its Nebula function returns. Scalar exports return normally.
- The [ELF sections](https://gabi.xinuos.com/elf/03-sheader.html) separate
  executable instructions from read-only bytes. Internal calls are resolved
  within `.text`. Literal references use PC-relative
  [relocations](https://gabi.xinuos.com/elf/06-reloc.html) against `.rodata`.
  Code, literal data and relocation records are each bounded by 16 MiB. The
  compiler checks the complete object and exact public symbols before writing.

## Output and limits

Both target and panic policy must be explicit. Hosted runtime selection,
`--emit-cpp` and `--freestanding-toolchain-root` conflict with this output.
Unsupported inputs fail without invoking another backend. Use `-o file.o` to
override the default name. Keep outputs in a caller-controlled directory.
Publication stages all bytes and uses an atomic create. A repeat build may
reuse identical bytes. A changed object requires a fresh path. Symlinks and
different existing files are rejected.

This command emits only the object. It supplies no bootstrap toolchain receipt,
runtime, debugger information, linker or boot medium. The existing
[boot verification](../docs/universeos/qemu_boot_hello.md) still requires the
recorded `freestanding-object` path. Production hosted compilation still uses
C++23. The independent bootstrap gate `UOS-BE-002` remains planned.

Run [BLD-034](../tests/cases/build/BLD-034-native-object/verify.py) with
`python3 tests/run.py --suite build --filter 'BLD-034*' --binary build/nebula`.
It checks deterministic output, sections, exports, relocation targets and
invalid programs. On x86-64 Linux it also links C callers to the generated
objects, exercises all ready masks and starting positions for nine tasks, and
checks successful calls and invalid-opcode traps without entering the kernel.
