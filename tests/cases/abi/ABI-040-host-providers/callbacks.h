#pragma once

#include "provider.h"

static bool retain(void *object) {
  State *state = object;
  ++state->retains;
  if (state->refuse)
    return false;
  if (state->live++ != 0)
    ++state->invalid;
  if (state->invalidate) {
    /* A successful bind must have snapshotted every slot already. */
    state->invalidate->call_charge = NULL;
    state->invalidate->release = NULL;
  }
  return true;
}

static void release(void *object) {
  State *state = object;
  if (--state->live != 0)
    ++state->invalid;
  ++state->releases;
}

static State *access_state(void *object) {
  State *state = object;
  if (state->live != 1)
    ++state->invalid;
  ++state->calls;
  return state;
}

static void adjust(void *object, double rate, bool active) {
  State *state = access_state(object);
  state->rate = (int64_t)rate;
  state->active = active;
}

static bool enabled(void *object) { return access_state(object)->active; }

#ifdef OLD_QUOTA
static int64_t quota(void *object) {
#else
static double quota(void *object) {
#endif
  return access_state(object)->rate;
}

static int64_t charge(void *object, int64_t amount);

nbl_host_provider_v1 supply(State *state) {
  static const Pricing methods = {.retain = retain,
                                  .release = release,
                                  .call_adjust = adjust,
                                  .call_charge = charge,
                                  .call_enabled = enabled,
                                  .call_quota = quota};
  return nbl_host_consumer_consumer_Pricing_provide_v1(state, &methods);
}
