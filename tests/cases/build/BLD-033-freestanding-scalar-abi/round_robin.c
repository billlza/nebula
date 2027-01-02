#include <stdint.h>

extern int64_t nebula_uos_v1_i_iii_next_ready(int64_t start, int64_t mask, int64_t count);

// Exercise the actual kernel.nb export without entering the privileged boot path.
int main(void) {
  enum { tasks = 9 };
  for (unsigned ready = 0; ready < (1u << tasks); ++ready) {
    for (unsigned start = 0; start < tasks; ++start) {
      unsigned cursor = start;
      int64_t first = -1;
      for (unsigned offset = 0; offset < tasks; ++offset) {
        const unsigned slot = (start + offset) % tasks;
        if (!(ready & (1u << slot)))
          continue;
        if (nebula_uos_v1_i_iii_next_ready(cursor, ready, tasks) != slot)
          return 1;
        if (first < 0)
          first = slot;
        cursor = (slot + 1) % tasks;
      }
      // Empty masks must report -1. Every nonempty round must wrap to its first slot.
      if (nebula_uos_v1_i_iii_next_ready(cursor, ready, tasks) != first)
        return 2;
    }
  }
  for (unsigned n = 1; n <= 32; ++n) {
    const int64_t high = 1LL << (n - 1);
    if (nebula_uos_v1_i_iii_next_ready(0, high, n) != n - 1 ||
        nebula_uos_v1_i_iii_next_ready(n - 1, 1, n) != 0 ||
        nebula_uos_v1_i_iii_next_ready(0, high << 1, n) != -1)
      return 3;
  }
  return nebula_uos_v1_i_iii_next_ready(-1, 1, tasks) != -1 ||
         nebula_uos_v1_i_iii_next_ready(tasks, 1, tasks) != -1 ||
         nebula_uos_v1_i_iii_next_ready(0, -1, tasks) != -1 ||
         nebula_uos_v1_i_iii_next_ready(0, 1, 0) != -1 ||
         nebula_uos_v1_i_iii_next_ready(0, 1, 33) != -1;
}
