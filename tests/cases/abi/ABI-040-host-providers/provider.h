#pragma once

#include "consumer.h"

typedef nbl_host_consumer_consumer_Pricing_v1 Pricing;

typedef struct State {
  int retains;
  int releases;
  int live;
  int calls;
  int invalid;
  bool refuse;
  bool active;
  int64_t rate;
  Pricing *invalidate;
} State;

nbl_host_provider_v1 supply(State *state);
