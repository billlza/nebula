#include <exception>
#include <new>
#include <cstdint>
#include <memory>
#include <string>
#include <utility>
#include <variant>
#include <string_view>
namespace nebula::rt {
class UserPanic final : public std::exception {
  std::string message_;

public:
  explicit UserPanic(std::string message) : message_(std::move(message)) {}

  const char* what() const noexcept override { return message_.c_str(); }
};

template <typename T>
decltype(auto) access_object(T&& value) {
  return std::forward<T>(value);
}

template <typename T, typename F>
decltype(auto) project_value_ref(T&& value, F&& projector) {
  auto&& object = access_object(std::forward<T>(value));
  return std::forward<F>(projector)(object);
}

} // namespace nebula::rt

struct __nebula_ty_26ba42bc91e00ffc_Meter_host {
  template<class R, class... A> struct Method {
    std::shared_ptr<void> owner;
    R (*invoke)(void *, A...);
    R operator()(A... args) const { return invoke(owner.get(), args...); }
  };
  Method<void> call_mark;
  Method<double> call_quota;
  Method<std::int64_t, std::int64_t, double, bool> call_sample_Z;
};


struct __nebula_ty_863713392240b942_dyn_Meter_ {
  struct Host {
    __nebula_ty_26ba42bc91e00ffc_Meter_host value;
  };
  std::variant<Host> data;
  __nebula_ty_863713392240b942_dyn_Meter_(Host value) : data(std::in_place_index<0>, std::move(value)) {}
};

auto __nebula_fn_fc4970c3e18dd367_Meter_host_mark(const __nebula_ty_26ba42bc91e00ffc_Meter_host& receiver) -> void {
  auto invoke = receiver.call_mark;
  invoke();
}

auto __nebula_fn_5fdf4b563a99017c_Meter_dyn_mark(const __nebula_ty_863713392240b942_dyn_Meter_& argument0) -> void {
  ([&]() -> void { auto __nebula_match_0 = argument0; { const auto& __nebula_part_1 = nebula::rt::project_value_ref(__nebula_match_0, [&](auto&& __nebula_enum) -> decltype(auto) { return (std::get_if<typename __nebula_ty_863713392240b942_dyn_Meter_::Host>(&__nebula_enum.data)->value); }); const auto& receiver = __nebula_part_1; return __nebula_fn_fc4970c3e18dd367_Meter_host_mark(receiver); } })();
}

auto __nebula_fn_1fd1c322d6ec41_Meter_host_sample_Z(const __nebula_ty_26ba42bc91e00ffc_Meter_host& receiver, std::int64_t argument1, double argument2, bool argument3) -> std::int64_t {
  auto invoke = receiver.call_sample_Z;
  return invoke(argument1, argument2, argument3);
}

auto __nebula_fn_ed7a516f3c26b4da_Meter_dyn_sample_Z(const __nebula_ty_863713392240b942_dyn_Meter_& argument0, std::int64_t argument1, double argument2, bool argument3) -> std::int64_t {
  return ([&]() -> std::int64_t { auto __nebula_match_0 = argument0; { const auto& __nebula_part_1 = nebula::rt::project_value_ref(__nebula_match_0, [&](auto&& __nebula_enum) -> decltype(auto) { return (std::get_if<typename __nebula_ty_863713392240b942_dyn_Meter_::Host>(&__nebula_enum.data)->value); }); const auto& receiver = __nebula_part_1; return __nebula_fn_1fd1c322d6ec41_Meter_host_sample_Z(receiver, argument1, argument2, argument3); } })();
}

auto __nebula_fn_1fd524b8a9488b7c_read_Z(const __nebula_ty_863713392240b942_dyn_Meter_& meter, std::int64_t value, double scale, bool active) -> std::int64_t {
  __nebula_fn_5fdf4b563a99017c_Meter_dyn_mark(meter);
  return (__nebula_fn_ed7a516f3c26b4da_Meter_dyn_sample_Z(meter, value, scale, active) + static_cast<std::int64_t>(1));
}

#if defined(_WIN32)
#define NEBULA_CABI_EXPORT __declspec(dllexport)
#else
#define NEBULA_CABI_EXPORT
#endif

#include <stdint.h>
#include <cstring>
extern "C" {

#ifndef NBL_HOST_PROVIDER_V1_DEFINED
#define NBL_HOST_PROVIDER_V1_DEFINED
enum {
  NBL_HOST_OK = 0,
  NBL_HOST_ABI_MISMATCH = 1,
  NBL_HOST_INVALID_ARGUMENT = 2,
  NBL_HOST_RETAIN_FAILED = 3,
  NBL_HOST_PANIC = 4,
  NBL_HOST_ALLOCATION_FAILED = 5
};
typedef struct nbl_host_provider_v1 {
  uint64_t size;
  uint32_t version;
  const char *key;
  uint64_t key_size;
  const void *callbacks;
  uint64_t width;
  void *object;
} nbl_host_provider_v1;
#endif

#ifndef nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1_DEFINED
#define nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1_DEFINED
typedef struct nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1 {
  bool (*retain)(void *);
  void (*release)(void *);
  void (*call_mark)(void *);
  double (*call_quota)(void *);
  int64_t (*call_sampleZ5fZ5a)(void *, int64_t, double, bool);
} nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1;
#endif

}
namespace nebula::abi_entries {
extern "C" {
static int32_t entry_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a(const nbl_host_provider_v1 *provider, int64_t arg1, double arg2, bool arg3, int64_t *out) noexcept {
  if (!provider || !out) return NBL_HOST_INVALID_ARGUMENT;
  if (provider->size != sizeof(*provider) || provider->version != 1 ||
      !provider->key || provider->key_size != 98 ||
      provider->width != sizeof(nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1) ||
      std::string_view(provider->key, 98) != "kitZ2dZ5a_ioZ2ev1_Meter{call_mark()->void;call_quota()->f64;call_sampleZ5fZ5a(i64,f64,bool)->i64;}")
    return NBL_HOST_ABI_MISMATCH;
  void *object = provider->object;
  if (!object || !provider->callbacks) return NBL_HOST_INVALID_ARGUMENT;
  nbl_host_kitZ2dZ5a_ioZ2ev1_Meter_v1 table;
  std::memcpy(&table, provider->callbacks, sizeof(table));
  if (!table.retain || !table.release) return NBL_HOST_INVALID_ARGUMENT;
  if (!table.call_mark) return NBL_HOST_INVALID_ARGUMENT;
  if (!table.call_quota) return NBL_HOST_INVALID_ARGUMENT;
  if (!table.call_sampleZ5fZ5a) return NBL_HOST_INVALID_ARGUMENT;
  if (!table.retain(object)) return NBL_HOST_RETAIN_FAILED;
  try {
    const std::shared_ptr<void> owner(object, table.release);
    __nebula_ty_863713392240b942_dyn_Meter_ value = __nebula_ty_863713392240b942_dyn_Meter_::Host{{
      {owner, table.call_mark},
      {owner, table.call_quota},
      {owner, table.call_sampleZ5fZ5a},
    }};
    *out = ::__nebula_fn_1fd524b8a9488b7c_read_Z(std::move(value), arg1, arg2, arg3);
    return NBL_HOST_OK;
  } catch (const nebula::rt::UserPanic&) {
    return NBL_HOST_PANIC;
  } catch (const std::bad_alloc&) {
    return NBL_HOST_ALLOCATION_FAILED;
  }
}
static constexpr int32_t (*slot_entry_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a)(const nbl_host_provider_v1 *provider, int64_t arg1, double arg2, bool arg3, int64_t *out) = &entry_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a;
}
}
extern "C" NEBULA_CABI_EXPORT const void *nbl_dispatch_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a_lookup_v1(
    uint32_t version, const char *key, uint64_t size, uint64_t width) {
  if (version != 1 || !key || size != 146 ||
      width != sizeof(::nebula::abi_entries::slot_entry_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a) ||
      std::string_view(key, 146) != "kitZ2dZ5a_ioZ2ev1_readZ5fZ5a:kitZ2dZ5a_ioZ2ev1_Meter{call_mark()->void;call_quota()->f64;call_sampleZ5fZ5a(i64,f64,bool)->i64;}(i64,f64,bool)->i64") return nullptr;
  return &::nebula::abi_entries::slot_entry_kitZ2dZ5a_ioZ2ev1_readZ5fZ5a;
}
