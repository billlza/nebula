#include <stdint.h>
#include <sys/resource.h>

extern int64_t nebula_uos_v1_i_ibiiii_relay(int64_t, _Bool, int64_t, int64_t, int64_t, int64_t);
extern int64_t nebula_uos_v1_i_ii_divide(int64_t, int64_t);
extern int64_t nebula_uos_v1_i_ii_remain(int64_t, int64_t);
extern _Bool nebula_uos_v1_b_ii_guarded(int64_t, int64_t);
extern int64_t nebula_uos_v1_i_i_byte(int64_t);
extern int64_t nebula_uos_v1_i_i_loop_sum(int64_t);
extern int64_t nebula_uos_v1_i_ii_exchange(int64_t, int64_t);

int main(int argc, char **argv) {
  int64_t word = 42;
  const int64_t address = (int64_t)(intptr_t)&word;
  if (argc == 2) {
    const struct rlimit limit = {0, 0};
    if (setrlimit(RLIMIT_CORE, &limit))
      return 1;
    switch (argv[1][0]) {
    case 'a':
      nebula_uos_v1_i_ibiiii_relay(INT64_MAX, 1, 1, 0, 0, 0);
      break;
    case 'm':
      nebula_uos_v1_i_ibiiii_relay(0, 1, INT64_MIN, 0, 0, 0);
      break;
    case 'd':
      nebula_uos_v1_i_ii_divide(INT64_MIN, -1);
      break;
    case 'r':
      nebula_uos_v1_i_ii_remain(INT64_MIN, -1);
      break;
    case 'z':
      nebula_uos_v1_i_ii_divide(1, 0);
      break;
    case 'b':
      nebula_uos_v1_i_i_byte(-1);
      break;
    case 'e':
      nebula_uos_v1_i_i_byte(3);
      break;
    case 'u':
      nebula_uos_v1_i_ii_exchange(address + 1, 0);
      break;
    }
    return 2; // Each negative probe must have terminated at UD2.
  }
  if (nebula_uos_v1_i_ibiiii_relay(-17, 1, 1, 2, 3, 4) != 23 ||
      nebula_uos_v1_i_ibiiii_relay(INT64_MIN, 0, 0, 0, 0, 0) != INT64_MIN)
    return 3;
  if (nebula_uos_v1_i_ii_divide(-17, 3) != -5 || nebula_uos_v1_i_ii_remain(-17, 3) != -2 ||
      nebula_uos_v1_i_ii_divide(INT64_MIN, 1) != INT64_MIN || !nebula_uos_v1_b_ii_guarded(7, 0) ||
      nebula_uos_v1_b_ii_guarded(-7, 2))
    return 4;
  if (nebula_uos_v1_i_i_byte(0) != 'A' || nebula_uos_v1_i_i_byte(1) != '\n' ||
      nebula_uos_v1_i_i_byte(2) != -1 || nebula_uos_v1_i_i_loop_sum(10) != 9)
    return 5;
  return nebula_uos_v1_i_ii_exchange(address, -37) != 42 || word != -37;
}
