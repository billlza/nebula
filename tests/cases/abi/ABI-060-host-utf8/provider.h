#pragma once
#include "text.h"

typedef struct Probe {
  unsigned retained, released, transforms, saves, accepts;
  bool refuse, invalid_title, alive, invalid;
  char *change;
  char saved[128];
  uint64_t saved_size;
} Probe;

#ifdef __cplusplus
extern "C" {
#endif
nbl_host_provider_v1 labels(Probe *probe);
nbl_host_provider_v1 scalar(Probe *probe);
#ifdef __cplusplus
}
#endif
