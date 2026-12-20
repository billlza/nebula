#include "callbacks.h"

static int64_t charge(void *object, int64_t amount) { return amount * access_state(object)->rate; }
