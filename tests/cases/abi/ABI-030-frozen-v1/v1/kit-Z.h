#ifndef NEBULA_CABI_nbl_abi_kitZ2dZ5a_H
#define NEBULA_CABI_nbl_abi_kitZ2dZ5a_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#if defined(__cplusplus)
extern "C" {
#endif

#define NEBULA_CABI_API

NEBULA_CABI_API int64_t nebula_kit_Z_io_v1_revision(void);
NEBULA_CABI_API int64_t nebula_kit_Z_io_v1_mix_Z(int64_t base, double scale, bool enabled, int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, int64_t f, int64_t g);
NEBULA_CABI_API double nebula_kit_Z_io_v1_half(double x);
NEBULA_CABI_API bool nebula_kit_Z_io_v1_flip(bool b);
NEBULA_CABI_API void nebula_kit_Z_io_v1_ping(void);

NEBULA_CABI_API const void *nbl_abi_kitZ2dZ5a_lookup(
    uint32_t version, const char *key, uint64_t size, uint64_t width);

typedef struct nbl_abi_kitZ2dZ5a_v1 {
  bool (*nebula_kit_Z_io_v1_flip)(bool);
  double (*nebula_kit_Z_io_v1_half)(double);
  int64_t (*nebula_kit_Z_io_v1_mix_Z)(int64_t, double, bool, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);
  void (*nebula_kit_Z_io_v1_ping)(void);
  int64_t (*nebula_kit_Z_io_v1_revision)(void);
} nbl_abi_kitZ2dZ5a_v1;

static inline bool nbl_abi_kitZ2dZ5a_bind_v1(nbl_abi_kitZ2dZ5a_v1 *out) {
  nbl_abi_kitZ2dZ5a_v1 pending;
  const void *slot;
  if (!out) return false;
  slot = nbl_abi_kitZ2dZ5a_lookup(1, "nebula_kit_Z_io_v1_flip:ioZ2ev1.flip(bool)->bool", 48, sizeof(pending.nebula_kit_Z_io_v1_flip));
  if (!slot) return false;
  memcpy(&pending.nebula_kit_Z_io_v1_flip, slot, sizeof(pending.nebula_kit_Z_io_v1_flip));
  slot = nbl_abi_kitZ2dZ5a_lookup(1, "nebula_kit_Z_io_v1_half:ioZ2ev1.half(f64)->f64", 46, sizeof(pending.nebula_kit_Z_io_v1_half));
  if (!slot) return false;
  memcpy(&pending.nebula_kit_Z_io_v1_half, slot, sizeof(pending.nebula_kit_Z_io_v1_half));
  slot = nbl_abi_kitZ2dZ5a_lookup(1, "nebula_kit_Z_io_v1_mix_Z:ioZ2ev1.mixZ5fZ5a(i64,f64,bool,i64,i64,i64,i64,i64,i64,i64)->i64", 89, sizeof(pending.nebula_kit_Z_io_v1_mix_Z));
  if (!slot) return false;
  memcpy(&pending.nebula_kit_Z_io_v1_mix_Z, slot, sizeof(pending.nebula_kit_Z_io_v1_mix_Z));
  slot = nbl_abi_kitZ2dZ5a_lookup(1, "nebula_kit_Z_io_v1_ping:ioZ2ev1.ping()->void", 44, sizeof(pending.nebula_kit_Z_io_v1_ping));
  if (!slot) return false;
  memcpy(&pending.nebula_kit_Z_io_v1_ping, slot, sizeof(pending.nebula_kit_Z_io_v1_ping));
  slot = nbl_abi_kitZ2dZ5a_lookup(1, "nebula_kit_Z_io_v1_revision:ioZ2ev1.revision()->i64", 51, sizeof(pending.nebula_kit_Z_io_v1_revision));
  if (!slot) return false;
  memcpy(&pending.nebula_kit_Z_io_v1_revision, slot, sizeof(pending.nebula_kit_Z_io_v1_revision));
  *out = pending;
  return true;
}

#if defined(__cplusplus)
}
#endif

#endif
