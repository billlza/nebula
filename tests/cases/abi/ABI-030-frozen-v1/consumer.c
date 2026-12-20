#include "kit-Z.h"
#include <stdio.h>
#include <string.h>

#ifdef __cplusplus
#include <type_traits>
#define CHECK_TYPE(expr, type) static_assert(std::is_same_v<decltype(expr), type>, #expr)
#else
#define CHECK_TYPE(expr, type) _Static_assert(_Generic((expr), type: 1, default: 0), #expr)
#endif

typedef nbl_abi_kitZ2dZ5a_v1 Api;
typedef const void *(*Lookup)(uint32_t, const char *, uint64_t, uint64_t);
typedef int64_t (*Mix)(int64_t, double, bool, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t,
                       int64_t);

#define CHECK_EXPORT(name, type)                                                                   \
  CHECK_TYPE(&name, type);                                                                         \
  CHECK_TYPE(((Api *)0)->name, type)

CHECK_TYPE(&nbl_abi_kitZ2dZ5a_lookup, Lookup);
CHECK_TYPE(&nbl_abi_kitZ2dZ5a_bind_v1, bool (*)(Api *));
CHECK_EXPORT(nebula_kit_Z_io_v1_revision, int64_t (*)(void));
CHECK_EXPORT(nebula_kit_Z_io_v1_mix_Z, Mix);
CHECK_EXPORT(nebula_kit_Z_io_v1_half, double (*)(double));
CHECK_EXPORT(nebula_kit_Z_io_v1_flip, bool (*)(bool));
CHECK_EXPORT(nebula_kit_Z_io_v1_ping, void (*)(void));
#ifdef WITH_EXTRA
CHECK_EXPORT(nebula_kit_Z_io_v1_z_extra, int64_t (*)(void));
#endif

#define REQUIRE(expr)                                                                              \
  do {                                                                                             \
    if (!(expr)) {                                                                                 \
      fprintf(stderr, "v1 check failed at line %d: %s\n", __LINE__, #expr);                        \
      return 1;                                                                                    \
    }                                                                                              \
  } while (0)

static bool mixed_call(Mix mix) {
  // Keep a signed value beyond double precision and force stack arguments.
  const int64_t base = -INT64_C(9007199254740993);
  return mix && mix(base, 1.25, true, 1, 2, 3, 4, 5, 6, 7) == base + 28 &&
         mix(base, 1.25, false, 1, 2, 3, 4, 5, 6, 7) == -1 &&
         mix(base, 0x1.4000000000001p0, true, 1, 2, 3, 4, 5, 6, 7) == -2;
}

int main(int argc, char **argv) {
  REQUIRE(argc == 2 && (!strcmp(argv[1], "1") || !strcmp(argv[1], "2")));
  const int revision = argv[1][0] - '0';
  REQUIRE(nebula_kit_Z_io_v1_revision() == revision);
  REQUIRE(mixed_call(nebula_kit_Z_io_v1_mix_Z));
  REQUIRE(nebula_kit_Z_io_v1_half(0x1.0000000000001p0) == 0x1.0000000000001p-1);
  REQUIRE(!nebula_kit_Z_io_v1_flip(true) && nebula_kit_Z_io_v1_flip(false));
  nebula_kit_Z_io_v1_ping();

  // The trailing byte is readable but outside the key. A lookup must use size,
  // even when the byte following the key is not a string terminator.
  const char key[] =
    "nebula_kit_Z_io_v1_mix_Z:ioZ2ev1.mixZ5fZ5a(i64,f64,bool,i64,i64,i64,i64,i64,i64,i64)->i64!";
  const char reordered[] =
    "nebula_kit_Z_io_v1_mix_Z:ioZ2ev1.mixZ5fZ5a(f64,i64,bool,i64,i64,i64,i64,i64,i64,i64)->i64";
  const char renamed[] =
    "nebula_kit_Z_io_v1_mix_Z:ioZ5fv1.mixZ5fZ5a(i64,f64,bool,i64,i64,i64,i64,i64,i64,i64)->i64";
  const uint64_t size = sizeof(key) - 2;
  const uint64_t width = sizeof(Mix);
  const void *slot = nbl_abi_kitZ2dZ5a_lookup(1, key, size, width);
  REQUIRE(slot);
  Mix mix;
  memcpy(&mix, slot, sizeof(mix));
  REQUIRE(mixed_call(mix));
  REQUIRE(!nbl_abi_kitZ2dZ5a_lookup(2, key, size, width));
  REQUIRE(!nbl_abi_kitZ2dZ5a_lookup(1, NULL, size, width));
  REQUIRE(!nbl_abi_kitZ2dZ5a_lookup(1, key, size + 1, width));
  REQUIRE(!nbl_abi_kitZ2dZ5a_lookup(1, key, size, width + (UINT64_C(1) << 32)));
  REQUIRE(!nbl_abi_kitZ2dZ5a_lookup(1, reordered, sizeof(reordered) - 1, width));
  REQUIRE(!nbl_abi_kitZ2dZ5a_lookup(1, renamed, sizeof(renamed) - 1, width));
  REQUIRE(!nbl_abi_kitZ2dZ5a_bind_v1(NULL));

#ifdef __cplusplus
  Api api{};
#else
  Api api = {0};
#endif
#ifdef WITH_EXTRA
  // The extra symbol must never be imported directly. An older image must
  // load successfully, reject the bind and leave every existing pointer alone.
  if (revision == 1) {
    api.nebula_kit_Z_io_v1_revision = nebula_kit_Z_io_v1_revision;
    api.nebula_kit_Z_io_v1_mix_Z = nebula_kit_Z_io_v1_mix_Z;
    api.nebula_kit_Z_io_v1_half = nebula_kit_Z_io_v1_half;
    api.nebula_kit_Z_io_v1_flip = nebula_kit_Z_io_v1_flip;
    api.nebula_kit_Z_io_v1_ping = nebula_kit_Z_io_v1_ping;
    api.nebula_kit_Z_io_v1_z_extra = nebula_kit_Z_io_v1_revision;
    REQUIRE(!nbl_abi_kitZ2dZ5a_bind_v1(&api));
    REQUIRE(api.nebula_kit_Z_io_v1_revision == nebula_kit_Z_io_v1_revision);
    REQUIRE(api.nebula_kit_Z_io_v1_mix_Z == nebula_kit_Z_io_v1_mix_Z);
    REQUIRE(api.nebula_kit_Z_io_v1_half == nebula_kit_Z_io_v1_half);
    REQUIRE(api.nebula_kit_Z_io_v1_flip == nebula_kit_Z_io_v1_flip);
    REQUIRE(api.nebula_kit_Z_io_v1_ping == nebula_kit_Z_io_v1_ping);
    REQUIRE(api.nebula_kit_Z_io_v1_z_extra == nebula_kit_Z_io_v1_revision);
    puts("rejected");
    return 0;
  }
#endif

  REQUIRE(nbl_abi_kitZ2dZ5a_bind_v1(&api));
  REQUIRE(api.nebula_kit_Z_io_v1_revision && api.nebula_kit_Z_io_v1_half &&
          api.nebula_kit_Z_io_v1_flip && api.nebula_kit_Z_io_v1_ping);
  REQUIRE(api.nebula_kit_Z_io_v1_revision() == revision);
  REQUIRE(mixed_call(api.nebula_kit_Z_io_v1_mix_Z));
  REQUIRE(api.nebula_kit_Z_io_v1_half(0x1.0000000000001p0) == 0x1.0000000000001p-1);
  REQUIRE(!api.nebula_kit_Z_io_v1_flip(true) && api.nebula_kit_Z_io_v1_flip(false));
  api.nebula_kit_Z_io_v1_ping();
#ifdef WITH_EXTRA
  REQUIRE(api.nebula_kit_Z_io_v1_z_extra && api.nebula_kit_Z_io_v1_z_extra() == 42);
#endif
  puts("bound");
  return 0;
}
