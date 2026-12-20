#pragma once

#include "codegen/c_abi.hpp"

#include <algorithm>
#include <string_view>
#include <vector>

namespace nebula::codegen::host_dispatch::utf8 {

using frontend::Ty;

inline bool text(const Ty &ty) { return ty.kind == Ty::Kind::String; }

inline bool has_text(const std::vector<nir::Field> &fields) {
  return std::ranges::any_of(fields, [](const auto &field) {
    return text(*field.ty.callable_ret) || std::ranges::any_of(field.ty.callable_params, text);
  });
}

inline bool uses_text(const CAbiFunction &fn) {
  return !fn.host_callbacks.empty() &&
         (text(fn.ret) ||
          std::ranges::any_of(fn.params, [](const auto &p) { return text(p.ty); }) ||
          has_text(fn.host_callbacks));
}

// Only host adapters may use these spellings. Never widen c_abi::scalar.
inline const char *argument(const Ty &ty) {
  return text(ty) ? "nbl_host_utf8_view_v1" : c_abi::scalar(ty).c;
}

inline const char *output(const Ty &ty) {
  return text(ty) ? "nbl_host_utf8_result_v1" : c_abi::scalar(ty).c;
}

inline const char *value(const Ty &ty) { return text(ty) ? "std::string" : c_abi::scalar(ty).cpp; }

inline const char *code(const Ty &ty) { return text(ty) ? "utf8" : c_abi::scalar(ty).code; }

inline constexpr std::string_view declarations = R"(
#ifndef NBL_HOST_UTF8_V1_DEFINED
#define NBL_HOST_UTF8_V1_DEFINED
enum {
  NBL_HOST_INVALID_UTF8 = 6,
  NBL_HOST_UTF8_TOO_LONG = 7,
  NBL_HOST_PROVIDER_FAILED = 8,
  NBL_HOST_UTF8_LIMIT = 16777216
};
/* Borrowed for this call only. Byte count excludes any terminator. */
typedef struct nbl_host_utf8_view_v1 {
  const char *data;
  uint64_t size;
} nbl_host_utf8_view_v1;
/* A provider returning String must write exactly once before it returns. */
typedef struct nbl_host_utf8_sink_v1 {
  void *context;
  bool (*write)(void *, nbl_host_utf8_view_v1);
} nbl_host_utf8_sink_v1;
/* Zero-initialize, never duplicate ownership, drop before reuse or unload. */
typedef struct nbl_host_utf8_result_v1 {
  nbl_host_utf8_view_v1 view;
  void *owner;
  void (*release)(void *);
} nbl_host_utf8_result_v1;
static inline void nbl_host_utf8_drop_v1(nbl_host_utf8_result_v1 *out) {
  if (out && out->release) {
    nbl_host_utf8_result_v1 old = *out;
    const nbl_host_utf8_result_v1 empty = {{0, 0}, 0, 0};
    *out = empty;
    old.release(old.owner);
  }
}
#endif
)";

// The provider writes through a synchronous sink. Its scratch storage can
// disappear before returning. Only the consumer allocates a persistent result,
// and the matching deleter remains in that same library and C++ runtime.
inline constexpr std::string_view runtime = R"(
#include <string_view>
#include <type_traits>
namespace nebula::host_utf8 {
struct Failure { int32_t status; };

inline std::string_view checked(nbl_host_utf8_view_v1 input) {
  if (input.size > NBL_HOST_UTF8_LIMIT || input.size > std::string{}.max_size())
    throw Failure{NBL_HOST_UTF8_TOO_LONG};
  if (!input.size) return "";
  if (!input.data) throw Failure{NBL_HOST_INVALID_ARGUMENT};
  const std::string_view text(input.data, static_cast<std::size_t>(input.size));
  if (!nebula::rt::is_valid_utf8(text)) throw Failure{NBL_HOST_INVALID_UTF8};
  return text;
}

template<class T>
using Argument = std::conditional_t<std::is_same_v<T, std::string>, nbl_host_utf8_view_v1, T>;

template<class T>
Argument<T> argument(const T& value) {
  if constexpr (std::is_same_v<T, std::string>) {
    const nbl_host_utf8_view_v1 view{value.data(), value.size()};
    checked(view);
    return view;
  } else {
    return value;
  }
}

inline int32_t copy(nbl_host_utf8_view_v1 input, std::string& target) noexcept {
  try {
    target = checked(input);
    return NBL_HOST_OK;
  } catch (const Failure& error) {
    return error.status;
  } catch (const std::bad_alloc&) {
    return NBL_HOST_ALLOCATION_FAILED;
  }
}

struct Delivery {
  std::string text;
  int32_t status = NBL_HOST_OK;
  bool called = false;
};

extern "C" {
static inline bool nbl_host_utf8_write_v1(void *context, nbl_host_utf8_view_v1 input) noexcept {
  if (!context) return false;
  auto& output = *static_cast<Delivery *>(context);
  if (output.status != NBL_HOST_OK) return false;
  if (output.called) {
    output.status = NBL_HOST_PROVIDER_FAILED;
    return false;
  }
  output.called = true;
  output.status = copy(input, output.text);
  return output.status == NBL_HOST_OK;
}
static inline void nbl_host_utf8_delete_v1(void *owner) noexcept {
  delete static_cast<std::string *>(owner);
}
}

static inline nbl_host_utf8_result_v1 own(std::string text) {
  auto owner = std::make_unique<std::string>(std::move(text));
  const auto view = argument(*owner);
  return {view, owner.release(), nbl_host_utf8_delete_v1};
}

template<class R, class... A>
struct Method {
  std::shared_ptr<void> owner;
  R (*invoke)(void *, Argument<A>...);
  R operator()(const A&... args) const { return invoke(owner.get(), argument(args)...); }
};

template<class... A>
struct Method<std::string, A...> {
  std::shared_ptr<void> owner;
  bool (*invoke)(void *, Argument<A>..., nbl_host_utf8_sink_v1);
  std::string operator()(const A&... args) const {
    Delivery result;
    const bool ok = invoke(owner.get(), argument(args)..., {&result, nbl_host_utf8_write_v1});
    if (result.status != NBL_HOST_OK) throw Failure{result.status};
    if (!ok || !result.called) throw Failure{NBL_HOST_PROVIDER_FAILED};
    return std::move(result.text);
  }
};
} // namespace nebula::host_utf8
)";

} // namespace nebula::codegen::host_dispatch::utf8
