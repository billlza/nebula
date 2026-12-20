#include "lending-example.h"
#include <stdio.h>

int main(void) {
  nbl_abi_lendingZ2dexample_v1 api;
  if (!nbl_abi_lendingZ2dexample_bind_v1(&api)) return 1;
  if (api.nebula_lending_example_main_score(7, true, true) != 42) return 2;
  if (api.nebula_lending_example_main_score(7, false, true) != 42) return 3;
  if (api.nebula_lending_example_main_score(0, true, true) != 0) return 4;
  if (api.nebula_lending_example_main_score(7, false, false) != -1) return 5;
  if (api.nebula_lending_example_main_score(-1, false, true) != -2) return 6;
  puts("scoring-v1-ok");
  return 0;
}
