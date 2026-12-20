#pragma once

#include "kit-Z.h"

typedef nbl_host_provider_v1 Provider;
typedef nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1 Meter;

typedef struct Trace {
  int step;
  int errors;
  bool refuse;
} Trace;

#define INPUT (-INT64_C(9007199254740993))
#define SCALE 0x1.0000000000001p0

#ifdef __cplusplus
extern "C" {
#endif
Provider supply(Trace *trace);
#ifdef __cplusplus
}
#endif
