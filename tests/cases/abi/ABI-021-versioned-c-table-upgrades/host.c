#include "mathops.h"
#include <stdio.h>
#include <string.h>

static int64_t original_alpha(void) { return -1; }
static int64_t original_map(int64_t x, bool b) { return b ? -x : x; }

int main(int argc, char **argv) {
  if (argc != 2 || strlen(argv[1]) != 1)
    return 1;
  const int64_t version = argv[1][0] - '0';
  // Identify the loaded image without importing either direct function.
  const char *key = version == 6 ? "nebula_mathops_foo_bar_alpha:fooZ5fbar.alpha()->i64"
                                 : "nebula_mathops_foo_bar_alpha:fooZ2ebar.alpha()->i64";
  int64_t (*alpha)(void);
  const void *slot = nbl_abi_mathops_lookup(1, key, strlen(key), sizeof(alpha));
  if (!slot)
    return 2;
  memcpy(&alpha, slot, sizeof(alpha));
  if (alpha() != version)
    return 3;

  nbl_abi_mathops_v1 table = {
    .nebula_mathops_foo_bar_alpha = original_alpha,
    .nebula_mathops_foo_bar_map = original_map,
  };
  if (!nbl_abi_mathops_bind_v1(&table)) {
    // The first lookup succeeded for versions 3, 4 and 5. Nothing may leak
    // into the caller's table if a subsequent entry cannot be resolved.
    if (table.nebula_mathops_foo_bar_alpha != original_alpha ||
        table.nebula_mathops_foo_bar_map != original_map)
      return 4;
    puts("rejected");
    return 0;
  }
  if (version > 2)
    return 5;
  if (table.nebula_mathops_foo_bar_alpha() != version ||
      table.nebula_mathops_foo_bar_map(40, true) != 40 + version ||
      table.nebula_mathops_foo_bar_map(40, false) != 40)
    return 6;
  puts("bound");
  return 0;
}
