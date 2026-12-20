#include "provider.h"
#include <stdio.h>

#define CHECK(test)                                                                                \
  do {                                                                                             \
    if (!(test)) {                                                                                 \
      fprintf(stderr, "failed line %d: %s\n", __LINE__, #test);                                    \
      return 1;                                                                                    \
    }                                                                                              \
  } while (0)
#define TOTAL nbl_dispatch_consumer_consumer_total_v1

static int reject_invalid(nbl_host_provider_v1 provider) {
  int64_t result = -91;
  CHECK(TOTAL(NULL, 0, 0.0, false, &result) == NBL_HOST_INVALID_ARGUMENT);
  CHECK(TOTAL(&provider, 0, 0.0, false, NULL) == NBL_HOST_INVALID_ARGUMENT);
  nbl_host_provider_v1 bad = provider;
  bad.version = 2;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_ABI_MISMATCH);
  bad = provider;
  bad.size--;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_ABI_MISMATCH);
  bad = provider;
  bad.width--;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_ABI_MISMATCH);
  bad = provider;
  bad.key_size--;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_ABI_MISMATCH);
  bad = provider;
  bad.key = NULL;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_ABI_MISMATCH);
  bad = provider;
  bad.object = NULL;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_INVALID_ARGUMENT);
  bad = provider;
  bad.callbacks = NULL;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_INVALID_ARGUMENT);
  Pricing methods;
  memcpy(&methods, provider.callbacks, sizeof(methods));
  bad.callbacks = &methods;
  methods.retain = NULL;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_INVALID_ARGUMENT);
  memcpy(&methods, provider.callbacks, sizeof(methods));
  methods.release = NULL;
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_INVALID_ARGUMENT);
  memcpy(&methods, provider.callbacks, sizeof(methods));
  methods.call_quota = NULL; /* Never used, but part of the contract. */
  CHECK(TOTAL(&bad, 0, 0.0, false, &result) == NBL_HOST_INVALID_ARGUMENT);
  CHECK(result == -91);
  return 0;
}

int main(int argc, char **argv) {
  CHECK(argc == 2);
  State object = {0};
  nbl_host_provider_v1 provider = supply(&object);
  int64_t result = -91;
  if (strcmp(argv[1], "stale") == 0) {
    CHECK(provider.width == sizeof(Pricing));
    CHECK(TOTAL(&provider, 4, 3.0, true, &result) == NBL_HOST_ABI_MISMATCH);
    CHECK(result == -91 && !object.retains && !object.releases && !object.calls);
    puts("stale rejected");
    return 0;
  }
  bool add = strcmp(argv[1], "addition") == 0;
  CHECK(add || strcmp(argv[1], "multiplication") == 0);
  CHECK(!reject_invalid(provider));
  CHECK(!object.retains && !object.releases && !object.calls);
  object.refuse = true;
  CHECK(TOTAL(&provider, 4, 3.0, true, &result) == NBL_HOST_RETAIN_FAILED);
  CHECK(result == -91 && object.retains == 1 && !object.releases && !object.calls);
  object.refuse = false;
  Pricing snapshot;
  memcpy(&snapshot, provider.callbacks, sizeof(snapshot));
  object.invalidate = &snapshot;
  nbl_host_provider_v1 temporary = provider;
  temporary.callbacks = &snapshot;
  CHECK(TOTAL(&temporary, 4, 3.0, true, &result) == NBL_HOST_OK);
  CHECK(!snapshot.release && !snapshot.call_charge);
  CHECK(result == (add ? 15 : 27));
  CHECK(object.retains == 2 && object.releases == 1 && object.calls == 4 && !object.live);
  object.invalidate = NULL;
  CHECK(TOTAL(&provider, 2, 4.0, false, &result) == NBL_HOST_OK);
  CHECK(result == (add ? 7 : 12));
  CHECK(object.retains == 3 && object.releases == 2 && object.calls == 7 && !object.live);
  CHECK(nbl_dispatch_consumer_consumer_reset_v1(&provider) == NBL_HOST_OK);
  CHECK(object.rate == 1 && object.active && object.calls == 8);
  result = -91;
  CHECK(nbl_dispatch_consumer_consumer_rejected_v1(&provider, &result) == NBL_HOST_PANIC);
  CHECK(result == -91 && object.calls == 9 && !object.invalid && !object.live);
  CHECK(object.retains == 5 && object.releases == 4);
  puts(add ? "addition 15 7" : "multiplication 27 12");
  return 0;
}
