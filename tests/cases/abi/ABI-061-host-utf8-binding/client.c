#include "lens.h"
#include <stdio.h>

typedef nbl_host_utf8_view_v1 View;
typedef nbl_host_utf8_result_v1 Result;

static bool hold(void *object) {
  ++*(int *)object;
  return true;
}

static void drop(void *object) { ++*(int *)object; }

#ifdef STALE
typedef bool UnusedInput;
#else
typedef View UnusedInput;
#endif

static bool unused(void *object, UnusedInput value) {
  (void)object;
  (void)value;
  return false;
}

static bool write_text(void *object, View input, nbl_host_utf8_sink_v1 sink) {
  ++*(int *)object;
  return sink.write(sink.context, input);
}

static nbl_host_provider_v1 attach(int *count) {
  static const nbl_host_lens_lens_Lens_v1 table = {hold, drop, unused, write_text};
  return nbl_host_lens_lens_Lens_provide_v1(count, &table);
}

#ifdef STALE
nbl_host_provider_v1 stale_provider(int *count) { return attach(count); }

int32_t stale_entry(const nbl_host_provider_v1 *provider, View input, Result *out) {
  return nbl_dispatch_lens_lens_release_v1(provider, input, out);
}
#else
nbl_host_provider_v1 stale_provider(int *count);
int32_t stale_entry(const nbl_host_provider_v1 *provider, View input, Result *out);

int main(void) {
  int count = 0;
  const nbl_host_provider_v1 current = attach(&count), stale = stale_provider(&count);
  if (current.width != stale.width || current.key_size != stale.key_size ||
      memcmp(current.key, stale.key, (size_t)current.key_size) == 0)
    return 1;
  const char bytes[3] = {'a', 0, 'b'};
  const View input = {bytes, sizeof(bytes)};
  Result out = {0};
  if (stale_entry(&current, input, &out) != NBL_HOST_ABI_MISMATCH)
    return 2;
  if (nbl_dispatch_lens_lens_release_v1(&stale, input, &out) != NBL_HOST_ABI_MISMATCH)
    return 3;
  if (count || out.owner || out.release || out.view.data || out.view.size)
    return 4;
  if (nbl_dispatch_lens_lens_release_v1(&current, input, &out) != NBL_HOST_OK)
    return 5;
  if (count != 3 || !out.owner || !out.release || out.view.size != sizeof(bytes) ||
      memcmp(out.view.data, bytes, sizeof(bytes)) != 0)
    return 6;
  nbl_host_utf8_drop_v1(&out);
  if (out.owner || out.release || out.view.data || out.view.size)
    return 7;
  puts("same-width stale provider and consumer rejected before retention");
  return 0;
}
#endif
