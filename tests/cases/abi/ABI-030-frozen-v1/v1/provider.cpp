#include <algorithm>
#include <cstdint>
#include <string_view>
auto __nebula_fn_ac511c848310c0e6_flip(bool b) -> bool;

auto __nebula_fn_4acf5d7eeadb3c4_half(double x) -> double;

auto __nebula_fn_82f75e45429de00_mix_Z(std::int64_t base, double scale, bool enabled, std::int64_t a, std::int64_t b, std::int64_t c, std::int64_t d, std::int64_t e, std::int64_t f, std::int64_t g) -> std::int64_t;

auto __nebula_fn_3f252f1e27cd3549_ping() -> void;

auto __nebula_fn_606ec250fd87a7f8_revision() -> std::int64_t;

auto __nebula_fn_ac511c848310c0e6_flip(bool b) -> bool {
  return (!b);
}

auto __nebula_fn_4acf5d7eeadb3c4_half(double x) -> double {
  return (x / 2e+00);
}

auto __nebula_fn_82f75e45429de00_mix_Z(std::int64_t base, double scale, bool enabled, std::int64_t a, std::int64_t b, std::int64_t c, std::int64_t d, std::int64_t e, std::int64_t f, std::int64_t g) -> std::int64_t {
  if (!enabled) {
    return (static_cast<std::int64_t>(0) - static_cast<std::int64_t>(1));
  }
  if (scale != 1.25e+00) {
    return (static_cast<std::int64_t>(0) - static_cast<std::int64_t>(2));
  }
  return (((((((base + a) - (static_cast<std::int64_t>(2) * b)) + (static_cast<std::int64_t>(3) * c)) - (static_cast<std::int64_t>(4) * d)) + (static_cast<std::int64_t>(5) * e)) - (static_cast<std::int64_t>(6) * f)) + (static_cast<std::int64_t>(7) * g));
}

auto __nebula_fn_3f252f1e27cd3549_ping() -> void {
}

auto __nebula_fn_606ec250fd87a7f8_revision() -> std::int64_t {
  return static_cast<std::int64_t>(1);
}

#if defined(_WIN32)
#define NEBULA_CABI_EXPORT __declspec(dllexport)
#else
#define NEBULA_CABI_EXPORT
#endif

extern "C" NEBULA_CABI_EXPORT std::int64_t nebula_kit_Z_io_v1_revision() {
  return ::__nebula_fn_606ec250fd87a7f8_revision();
}
namespace nebula::abi_entries {
extern "C" {
static std::int64_t nbl_entry_nebula_kit_Z_io_v1_revision() noexcept {
  return ::__nebula_fn_606ec250fd87a7f8_revision();
}
static constexpr std::int64_t (*slot_nebula_kit_Z_io_v1_revision)() = &nbl_entry_nebula_kit_Z_io_v1_revision;
}
}

extern "C" NEBULA_CABI_EXPORT std::int64_t nebula_kit_Z_io_v1_mix_Z(std::int64_t base, double scale, bool enabled, std::int64_t a, std::int64_t b, std::int64_t c, std::int64_t d, std::int64_t e, std::int64_t f, std::int64_t g) {
  return ::__nebula_fn_82f75e45429de00_mix_Z(base, scale, enabled, a, b, c, d, e, f, g);
}
namespace nebula::abi_entries {
extern "C" {
static std::int64_t nbl_entry_nebula_kit_Z_io_v1_mix_Z(std::int64_t base, double scale, bool enabled, std::int64_t a, std::int64_t b, std::int64_t c, std::int64_t d, std::int64_t e, std::int64_t f, std::int64_t g) noexcept {
  return ::__nebula_fn_82f75e45429de00_mix_Z(base, scale, enabled, a, b, c, d, e, f, g);
}
static constexpr std::int64_t (*slot_nebula_kit_Z_io_v1_mix_Z)(std::int64_t base, double scale, bool enabled, std::int64_t a, std::int64_t b, std::int64_t c, std::int64_t d, std::int64_t e, std::int64_t f, std::int64_t g) = &nbl_entry_nebula_kit_Z_io_v1_mix_Z;
}
}

extern "C" NEBULA_CABI_EXPORT double nebula_kit_Z_io_v1_half(double x) {
  return ::__nebula_fn_4acf5d7eeadb3c4_half(x);
}
namespace nebula::abi_entries {
extern "C" {
static double nbl_entry_nebula_kit_Z_io_v1_half(double x) noexcept {
  return ::__nebula_fn_4acf5d7eeadb3c4_half(x);
}
static constexpr double (*slot_nebula_kit_Z_io_v1_half)(double x) = &nbl_entry_nebula_kit_Z_io_v1_half;
}
}

extern "C" NEBULA_CABI_EXPORT bool nebula_kit_Z_io_v1_flip(bool b) {
  return ::__nebula_fn_ac511c848310c0e6_flip(b);
}
namespace nebula::abi_entries {
extern "C" {
static bool nbl_entry_nebula_kit_Z_io_v1_flip(bool b) noexcept {
  return ::__nebula_fn_ac511c848310c0e6_flip(b);
}
static constexpr bool (*slot_nebula_kit_Z_io_v1_flip)(bool b) = &nbl_entry_nebula_kit_Z_io_v1_flip;
}
}

extern "C" NEBULA_CABI_EXPORT void nebula_kit_Z_io_v1_ping() {
  ::__nebula_fn_3f252f1e27cd3549_ping();
}
namespace nebula::abi_entries {
extern "C" {
static void nbl_entry_nebula_kit_Z_io_v1_ping() noexcept {
  ::__nebula_fn_3f252f1e27cd3549_ping();
}
static constexpr void (*slot_nebula_kit_Z_io_v1_ping)() = &nbl_entry_nebula_kit_Z_io_v1_ping;
}
}

extern "C" NEBULA_CABI_EXPORT const void* nbl_abi_kitZ2dZ5a_lookup(
    std::uint32_t version, const char* key, std::uint64_t size, std::uint64_t width) {
  if (version != 1 || !key || size > 89) return nullptr;
  struct Entry { std::string_view key; std::uint64_t width; const void* slot; };
  static constexpr Entry entries[] = {
    {"nebula_kit_Z_io_v1_flip:ioZ2ev1.flip(bool)->bool", sizeof(::nebula::abi_entries::slot_nebula_kit_Z_io_v1_flip), &::nebula::abi_entries::slot_nebula_kit_Z_io_v1_flip},
    {"nebula_kit_Z_io_v1_half:ioZ2ev1.half(f64)->f64", sizeof(::nebula::abi_entries::slot_nebula_kit_Z_io_v1_half), &::nebula::abi_entries::slot_nebula_kit_Z_io_v1_half},
    {"nebula_kit_Z_io_v1_mix_Z:ioZ2ev1.mixZ5fZ5a(i64,f64,bool,i64,i64,i64,i64,i64,i64,i64)->i64", sizeof(::nebula::abi_entries::slot_nebula_kit_Z_io_v1_mix_Z), &::nebula::abi_entries::slot_nebula_kit_Z_io_v1_mix_Z},
    {"nebula_kit_Z_io_v1_ping:ioZ2ev1.ping()->void", sizeof(::nebula::abi_entries::slot_nebula_kit_Z_io_v1_ping), &::nebula::abi_entries::slot_nebula_kit_Z_io_v1_ping},
    {"nebula_kit_Z_io_v1_revision:ioZ2ev1.revision()->i64", sizeof(::nebula::abi_entries::slot_nebula_kit_Z_io_v1_revision), &::nebula::abi_entries::slot_nebula_kit_Z_io_v1_revision},
  };
  const std::string_view query(key, static_cast<std::size_t>(size));
  const auto* end = entries + 5;
  const auto* match = std::lower_bound(entries, end, query,
    [](const Entry& e, std::string_view name) { return e.key < name; });
  if (match == end || match->key != query || match->width != width) return nullptr;
  return match->slot;
}
