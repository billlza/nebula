#include "engine.h"

#include <cstdio>
#include <string_view>

struct Counter {
  int retained = 0;
  int released = 0;
  int calls = 0;
};

extern "C" {
static bool retain(void *context) {
  ++static_cast<Counter *>(context)->retained;
  return true;
}
static void release(void *context) { ++static_cast<Counter *>(context)->released; }
static bool valid(void *context) {
  ++static_cast<Counter *>(context)->calls;
  return true;
}
static double factor(void *context, bool active, double amount) {
  ++static_cast<Counter *>(context)->calls;
  return active ? amount * 3.0 : 0.0;
}
}

int main(int argc, char **argv) {
  if (argc != 2)
    return 1;
  const bool compatible = std::string_view(argv[1]) != "incompatible";
  nbl_abi_engine_v1 exports;
  if (!nbl_abi_engine_bind_v1(&exports) || exports.nebula_engine_ops_scalar() != 5.0)
    return 2;
  Counter counts;
  const nbl_host_engine_ops_Adjust_v1 callbacks{retain, release, factor, valid};
  const auto provider = nbl_host_engine_ops_Adjust_provide_v1(&counts, &callbacks);

  const auto lookup = nbl_dispatch_engine_ops_eval_lookup_v1;
  using Entry = decltype(&nbl_dispatch_engine_ops_eval_v1);
  constexpr std::string_view key =
    "engine_ops_eval:engine_ops_Adjust{call_getZ5ffactor(bool,f64)->f64;call_valid()->bool;}"
    "(bool,f64)->f64";
  if (lookup(1, nullptr, key.size(), sizeof(Entry)) ||
      lookup(2, key.data(), key.size(), sizeof(Entry)) ||
      lookup(1, key.data(), key.size() - 1, sizeof(Entry)) ||
      lookup(1, key.data(), key.size(), sizeof(Entry) + 1))
    return 3;
  if ((lookup(1, key.data(), key.size(), sizeof(Entry)) != nullptr) != compatible)
    return 4;

  double result = -1.0;
  const auto status = nbl_dispatch_engine_ops_eval_v1(&provider, true, 3.5, &result);
  if (compatible) {
    if (status != NBL_HOST_OK || result != 10.5)
      return 5;
    if (counts.retained != 1 || counts.released != 1 || counts.calls != 2)
      return 6;
  } else {
    if (status != NBL_HOST_ABI_MISMATCH || result != -1.0)
      return 7;
    if (counts.retained || counts.released || counts.calls)
      return 8;
  }
  bool enabled = false;
  if (nbl_dispatch_engine_ops_allowed_v1(&provider, &enabled) != NBL_HOST_OK || !enabled)
    return 9;
  if (counts.retained != counts.released || counts.calls != (compatible ? 3 : 1))
    return 10;
  std::printf("%s %s\n", argv[1], compatible ? "accepted" : "refused");
}
