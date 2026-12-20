#ifndef NEBULA_CABI_kitZ2dZ5a_H
#define NEBULA_CABI_kitZ2dZ5a_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#if defined(__cplusplus)
extern "C" {
#endif

#define NEBULA_CABI_API


#ifndef NBL_HOST_PROVIDER_V1_DEFINED
#define NBL_HOST_PROVIDER_V1_DEFINED
enum {
  NBL_HOST_OK = 0,
  NBL_HOST_ABI_MISMATCH = 1,
  NBL_HOST_INVALID_ARGUMENT = 2,
  NBL_HOST_RETAIN_FAILED = 3,
  NBL_HOST_PANIC = 4,
  NBL_HOST_ALLOCATION_FAILED = 5
};
typedef struct nbl_host_provider_v1 {
  uint64_t size;
  uint32_t version;
  const char *key;
  uint64_t key_size;
  const void *callbacks;
  uint64_t width;
  void *object;
} nbl_host_provider_v1;
#endif

#ifndef nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1_DEFINED
#define nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1_DEFINED
typedef struct nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1 {
  bool (*retain)(void *);
  void (*release)(void *);
  void (*call_mark)(void *);
  double (*call_quota)(void *);
  int64_t (*call_sampleZ5fZ5a)(void *, int64_t, double, bool);
} nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1;
static inline nbl_host_provider_v1 nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_provide_v1(
    void *object, const nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1 *callbacks) {
  nbl_host_provider_v1 provider = {sizeof(nbl_host_provider_v1), 1, "kitZ2dZ5a_ioZ2ev1_Meter{call_mark()->void;call_quota()->f64;call_sampleZ5fZ5a(i64,f64,bool)->i64;}", 98, callbacks, sizeof(*callbacks), object};
  return provider;
}
#endif

NEBULA_CABI_API const void *nbl_dispatch_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a_lookup_v1(
    uint32_t version, const char *key, uint64_t size, uint64_t width);
static inline int32_t nbl_dispatch_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a_v1(const nbl_host_provider_v1 *provider, int64_t arg1, double arg2, bool arg3, int64_t *out) {
  int32_t (*entry)(const nbl_host_provider_v1 *provider, int64_t arg1, double arg2, bool arg3, int64_t *out);
  const void *slot = nbl_dispatch_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a_lookup_v1(1, "kitZ2dZ5a_ioZ2ev1_readZ5fZ5a:kitZ2dZ5a_ioZ2ev1_Meter{call_mark()->void;call_quota()->f64;call_sampleZ5fZ5a(i64,f64,bool)->i64;}(i64,f64,bool)->i64", 146, sizeof(entry));
  if (!slot) return NBL_HOST_ABI_MISMATCH;
  memcpy(&entry, slot, sizeof(entry));
  return entry(provider, arg1, arg2, arg3, out);
}

#if defined(__cplusplus)
}
#endif

#endif
