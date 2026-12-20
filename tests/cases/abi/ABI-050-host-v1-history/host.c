#include "provider.h"
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#ifdef __cplusplus
#include <type_traits>
#define ASSERT(expr) static_assert(expr, #expr)
#define TYPE(expr, type) static_assert(std::is_same_v<decltype(expr), type>, #expr)
#else
#include <stdalign.h>
#define ASSERT(expr) _Static_assert(expr, #expr)
#define TYPE(expr, type) _Static_assert(_Generic((expr), type: 1, default: 0), #expr)
#endif

#define LOOKUP nbl_dispatch_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a_lookup_v1
#define DISPATCH nbl_dispatch_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a_v1

#ifdef INTEGER_QUOTA
typedef int64_t Quota;
#define QUOTA_CODE "i64"
#else
typedef double Quota;
#define QUOTA_CODE "f64"
#endif

#define PROVIDER_KEY                                                                               \
  "kitZ2dZ5a_ioZ2ev1_Meter{call_mark()->void;call_quota()->" QUOTA_CODE                            \
  ";call_sampleZ5fZ5a(i64,f64,bool)->i64;}"
#ifdef SWAPPED
typedef int32_t (*Entry)(const Provider *, int64_t, bool, double, int64_t *);
#define SIGNATURE "(i64,bool,f64)->i64"
#else
typedef int32_t (*Entry)(const Provider *, int64_t, double, bool, int64_t *);
#define SIGNATURE "(i64,f64,bool)->i64"
#endif

// The descriptor and table both cross translation unit boundaries. Compare
// against ordinary native layout, including padding on this target.
typedef struct Envelope {
  uint64_t size;
  uint32_t version;
  const char *key;
  uint64_t key_size;
  const void *callbacks;
  uint64_t width;
  void *object;
} Envelope;

typedef struct Callbacks {
  bool (*retain)(void *);
  void (*release)(void *);
  void (*call_mark)(void *);
  Quota (*call_quota)(void *);
  int64_t (*call_sampleZ5fZ5a)(void *, int64_t, double, bool);
} Callbacks;

#define FIELD(actual, expected, name, type)                                                        \
  ASSERT(offsetof(actual, name) == offsetof(expected, name));                                      \
  TYPE(((actual *)0)->name, type)
ASSERT(sizeof(Provider) == sizeof(Envelope) && alignof(Provider) == alignof(Envelope));
FIELD(Provider, Envelope, size, uint64_t);
FIELD(Provider, Envelope, version, uint32_t);
FIELD(Provider, Envelope, key, const char *);
FIELD(Provider, Envelope, key_size, uint64_t);
FIELD(Provider, Envelope, callbacks, const void *);
FIELD(Provider, Envelope, width, uint64_t);
FIELD(Provider, Envelope, object, void *);
ASSERT(sizeof(Meter) == sizeof(Callbacks) && alignof(Meter) == alignof(Callbacks));
FIELD(Meter, Callbacks, retain, bool (*)(void *));
FIELD(Meter, Callbacks, release, void (*)(void *));
FIELD(Meter, Callbacks, call_mark, void (*)(void *));
FIELD(Meter, Callbacks, call_quota, Quota (*)(void *));
FIELD(Meter, Callbacks, call_sampleZ5fZ5a, int64_t (*)(void *, int64_t, double, bool));
TYPE(&nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_provide_v1, Provider (*)(void *, const Meter *));
TYPE(&LOOKUP, const void *(*)(uint32_t, const char *, uint64_t, uint64_t));
TYPE(&DISPATCH, Entry);
ASSERT(NBL_HOST_OK == 0 && NBL_HOST_ABI_MISMATCH == 1 && NBL_HOST_INVALID_ARGUMENT == 2 &&
       NBL_HOST_RETAIN_FAILED == 3 && NBL_HOST_PANIC == 4 && NBL_HOST_ALLOCATION_FAILED == 5);

#define CHECK(expr)                                                                                \
  do {                                                                                             \
    if (!(expr)) {                                                                                 \
      fprintf(stderr, "host dispatch line %d: %s\n", __LINE__, #expr);                             \
      return 1;                                                                                    \
    }                                                                                              \
  } while (0)

static int32_t invoke(Entry entry, const Provider *provider, bool active, int64_t *out) {
#ifdef SWAPPED
  return entry(provider, INPUT, active, SCALE, out);
#else
  return entry(provider, INPUT, SCALE, active, out);
#endif
}

int main(int argc, char **argv) {
  CHECK(argc == 2);
  const bool bad_entry = !strcmp(argv[1], "entry");
  const bool bad_provider = !strcmp(argv[1], "provider");
  CHECK(bad_entry || bad_provider || !strcmp(argv[1], "1") || !strcmp(argv[1], "2"));
  Trace trace = {0, 0, false};
  Provider provider = supply(&trace);
  CHECK(provider.size == sizeof(Provider) && provider.version == 1);
  CHECK(provider.object == &trace && provider.callbacks && provider.width == sizeof(Meter));
  CHECK(provider.key && provider.key_size == sizeof(PROVIDER_KEY) - 1);
  CHECK((memcmp(provider.key, PROVIDER_KEY, provider.key_size) != 0) == bad_provider);

  // The trailing byte is readable but outside the lookup key.
  const char key[] = "kitZ2dZ5a_ioZ2ev1_readZ5fZ5a:" PROVIDER_KEY SIGNATURE "!";
  const uint64_t size = sizeof(key) - 2;
  const uint64_t width = sizeof(Entry);
  const void *slot = LOOKUP(1, key, size, width);
  CHECK((slot == NULL) == bad_entry);
  int64_t result = -91;
  if (bad_entry || bad_provider) {
    CHECK(invoke(DISPATCH, &provider, true, &result) == NBL_HOST_ABI_MISMATCH);
    CHECK(result == -91 && !trace.step && !trace.errors);
    puts(bad_entry ? "entry rejected" : "provider rejected");
    return 0;
  }

  CHECK(!LOOKUP(2, key, size, width));
  CHECK(!LOOKUP(1, NULL, size, width));
  CHECK(!LOOKUP(1, key, size + 1, width));
  CHECK(!LOOKUP(1, key, size, width + (UINT64_C(1) << 32)));
  CHECK(invoke(DISPATCH, &provider, true, NULL) == NBL_HOST_INVALID_ARGUMENT);
  CHECK(!trace.step && !trace.errors);
  trace.refuse = true;
  CHECK(invoke(DISPATCH, &provider, true, &result) == NBL_HOST_RETAIN_FAILED);
  CHECK(result == -91 && trace.step == 1 && !trace.errors);
  trace.refuse = false;
  trace.step = 0;
  const int revision = argv[1][0] - '0';
  CHECK(invoke(DISPATCH, &provider, true, &result) == NBL_HOST_OK);
  CHECK(result == INPUT + revision && trace.step == 4 && !trace.errors);
  trace.step = 0;
  Entry entry;
  memcpy(&entry, slot, sizeof(entry));
  CHECK(entry && invoke(entry, &provider, false, &result) == NBL_HOST_OK);
  CHECK(result == -INPUT + revision && trace.step == 4 && !trace.errors);
  printf("revision %d\n", revision);
  return 0;
}
