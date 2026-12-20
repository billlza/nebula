#include "provider.h"

typedef nbl_host_utf8_view_v1 View;
typedef nbl_host_utf8_sink_v1 Sink;

static bool retain(void *ptr) {
  Probe *probe = ptr;
  ++probe->retained;
  if (probe->alive)
    probe->invalid = true;
  if (probe->refuse)
    return false;
  if (probe->change)
    *probe->change = '!';
  probe->alive = true;
  return true;
}

static Probe *live(void *ptr) {
  Probe *probe = ptr;
  if (!probe->alive)
    probe->invalid = true;
  return probe;
}

static void release(void *ptr) {
  Probe *probe = live(ptr);
  ++probe->released;
  probe->alive = false;
}

static bool yes(void *ptr) { return live(ptr)->alive; }

static bool accepts(void *ptr, bool flag, View input) {
  ++live(ptr)->accepts;
  if (flag)
    return input.size == NBL_HOST_UTF8_LIMIT && input.data[input.size - 1] == 'X';
  return input.size == 3 && memcmp(input.data, "A\0B", 3) == 0;
}

static void save(void *ptr, View text) {
  Probe *probe = live(ptr);
  ++probe->saves;
  if (text.size > sizeof(probe->saved)) {
    probe->invalid = true;
    return;
  }
  probe->saved_size = text.size;
  if (text.size)
    memcpy(probe->saved, text.data, (size_t)text.size);
}

static bool title(void *ptr, Sink sink) {
  const View value = {live(ptr)->invalid_title ? "\xed\xa0\x80" : "A\0B", 3};
  return sink.write(sink.context, value);
}

static bool transform(void *ptr, View input, int64_t mode, View suffix, Sink sink) {
  ++live(ptr)->transforms;
  switch (mode) {
  case 1:
    return sink.write(sink.context, (View){"\xc0\x80", 2});
  case 2:
    return sink.write(sink.context, (View){NULL, 1});
  case 3:
    return sink.write(sink.context, (View){"", UINT64_MAX});
  case 4:
    return true; /* No write. */
  case 5:
    (void)sink.write(sink.context, input);
    (void)sink.write(sink.context, input);
    return true;
  case 6:
    (void)sink.write(sink.context, input);
    return false;
  case 7:
    return sink.write(sink.context, (View){NULL, 0});
  case 8:
    /* A second write must never erase the error from the first. */
    (void)sink.write(sink.context, (View){"\xff", 1});
    (void)sink.write(sink.context, input);
    return true;
  }
  char scratch[128];
  if (input.size > sizeof(scratch) || suffix.size > sizeof(scratch) - input.size)
    return false;
  if (input.size)
    memcpy(scratch, input.data, (size_t)input.size);
  if (suffix.size)
    memcpy(scratch + input.size, suffix.data, (size_t)suffix.size);
  const bool ok = sink.write(sink.context, (View){scratch, input.size + suffix.size});
  memset(scratch, '?', sizeof(scratch));
  return ok;
}

nbl_host_provider_v1 labels(Probe *probe) {
  static const nbl_host_text_text_Labels_v1 table = {
    retain, release, accepts, save, title, transform,
  };
  return nbl_host_text_text_Labels_provide_v1(probe, &table);
}

nbl_host_provider_v1 scalar(Probe *probe) {
  static const nbl_host_text_text_Scalar_v1 table = {retain, release, yes};
  return nbl_host_text_text_Scalar_provide_v1(probe, &table);
}
