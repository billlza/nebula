#include "calculator.h"
#include <stdio.h>

typedef const void *(*Lookup)(uint32_t, const char *, uint64_t, uint64_t);
_Static_assert(_Generic(&nbl_abi_calculator_lookup, Lookup: 1, default: 0),
               "the lookup function signature is part of the C ABI");

int main(void) {
  nbl_abi_calculator_v1 table;
  const char key[] = "nebula_calculator_compute:calculator.compute(i64,bool)->i64";
  const char wrong[] = "nebula_calculator_compute:calculator.compute(f64,bool)->i64";
  const uint64_t length = sizeof(key) - 1;
  const uint64_t width = sizeof(table.nebula_calculator_compute);
  if (!nbl_abi_calculator_lookup(1, key, length, width))
    return 1;
  if (nbl_abi_calculator_lookup(0, key, length, width) ||
      nbl_abi_calculator_lookup(2, key, length, width) ||
      nbl_abi_calculator_lookup(1, NULL, length, width) ||
      nbl_abi_calculator_lookup(1, key, length - 1, width) ||
      nbl_abi_calculator_lookup(1, key, length + 1, width) ||
      nbl_abi_calculator_lookup(1, wrong, sizeof(wrong) - 1, width) ||
      nbl_abi_calculator_lookup(1, key, length, width - 1) ||
      nbl_abi_calculator_lookup(1, key, length, width + 1))
    return 2;
  if (nbl_abi_calculator_bind_v1(NULL) || !nbl_abi_calculator_bind_v1(&table))
    return 3;
  if (table.nebula_calculator_compute(7, false) != 42 ||
      table.nebula_calculator_compute(7, true) != 42 ||
      table.nebula_calculator_compute(1, false) != 36 ||
      table.nebula_calculator_compute(1, true) != 6)
    return 4;
  if (table.nebula_calculator_half(9.0) != 4.5 || table.nebula_calculator_flip(true) ||
      !table.nebula_calculator_flip(false))
    return 5;
  table.nebula_calculator_ping();
  if (nebula_calculator_compute(2, true) != 12)
    return 6;
  puts("v1-table-ok");
  return 0;
}
