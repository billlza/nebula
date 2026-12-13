#include "secure_memory.hpp"
#include "nebula_crypto_native.h"

#include <algorithm>
#include <cstdint>
#include <iostream>
#include <type_traits>
#include <utility>

namespace {

using nebula::crypto_native::checked_input;
using nebula::crypto_native::PackedSecret;
using nebula::crypto_native::SecretBytesOwner;
using nebula::rt::Bytes;

template <typename T>
concept CanBorrow = requires(T &&value) { checked_input<32>(std::forward<T>(value), "key"); };
static_assert(CanBorrow<const Bytes &> && !CanBorrow<Bytes> && !CanBorrow<const Bytes>);
static_assert(!std::is_copy_constructible_v<SecretBytesOwner>);

template <std::size_t Prefix, std::size_t Suffix> bool check_layout() {
  using Layout = PackedSecret<Prefix, Suffix>;
  constexpr auto total = Prefix + Suffix;
  auto result = Layout::generate("test", [](std::uint8_t *first, std::uint8_t *second) {
    if (first + Prefix != second)
      return 1;
    std::fill_n(first, Prefix, 0x61);
    std::fill_n(second, Suffix, 0x62);
    first[Prefix - 1] = 0;
    second[0] = 0xff;
    return 0;
  });
  const auto *packed = nebula::rt::result_ok_ptr(result);
  if (!packed || packed->data.size() != total)
    return false;
  const auto view = checked_input<total>(*packed, "test");
  if (view.data() != reinterpret_cast<const std::uint8_t *>(packed->data.data()))
    return false;
  auto prefix = Layout::public_part(*packed, "test", "prefix");
  auto suffix = Layout::secret_part(*packed, "test", "suffix");
  if (prefix.data.size() != Prefix || suffix.data.size() != Suffix ||
      prefix.data + suffix.data != packed->data)
    return false;
  prefix.data.back() = 'x';
  suffix.data.front() = 'y';
  return view.front() == 'a' && view[Prefix - 1] == 0 && view[Prefix] == 0xff && view.back() == 'b';
}

bool rejects_partial_output() {
  const auto result =
    PackedSecret<64, 32>::generate("write", [](std::uint8_t *first, std::uint8_t *second) {
      first[0] = 1;
      second[0] = 2;
      return -1;
    });
  const auto *error = nebula::rt::result_err_ptr(result);
  return error && *error == "write failed" && nebula::rt::result_ok_ptr(result) == nullptr;
}

} // namespace

int main() {
  if (!check_layout<NEBULA_CRYPTO_ML_KEM_768_PUBLIC_KEY_BYTES,
                    NEBULA_CRYPTO_ML_KEM_768_SECRET_KEY_BYTES>() ||
      !check_layout<NEBULA_CRYPTO_ML_KEM_768_CIPHERTEXT_BYTES,
                    NEBULA_CRYPTO_ML_KEM_768_SHARED_SECRET_BYTES>() ||
      !check_layout<NEBULA_CRYPTO_ML_DSA_65_PUBLIC_KEY_BYTES,
                    NEBULA_CRYPTO_ML_DSA_65_SECRET_KEY_BYTES>()) {
    std::cerr << "packed output changed field boundaries or aliased an exported field\n";
    return 1;
  }
  if (!rejects_partial_output()) {
    std::cerr << "partial output was exported or the provider error was lost\n";
    return 1;
  }
}
