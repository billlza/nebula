#include "provider.h"

#ifdef __cplusplus
extern "C" {
#endif

static Trace *event(void *object, int step) {
  Trace *trace = (Trace *)object;
  if (++trace->step != step)
    ++trace->errors;
  return trace;
}

static bool retain(void *object) { return !event(object, 1)->refuse; }
static void mark(void *object) { event(object, 2); }

static int64_t sample(void *object, int64_t value, double scale, bool active) {
  Trace *trace = event(object, 3);
  if (scale != SCALE || value != INPUT)
    ++trace->errors;
  return active ? INPUT : -INPUT;
}

static void release(void *object) { event(object, 4); }

#ifdef INTEGER_QUOTA
static int64_t quota(void *object) {
#else
static double quota(void *object) {
#endif
  ++((Trace *)object)->errors;
  return 0;
}

Provider supply(Trace *trace) {
  static const Meter methods = {retain, release, mark, quota, sample};
  return nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_provide_v1(trace, &methods);
}

#ifdef __cplusplus
}
#endif
