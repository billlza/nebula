#include "cli/artifact_digest.hpp"

#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace {

struct Vector {
  std::size_t size;
  std::string_view expected;
};

// hashlib.sha256(bytes((13 * i + 3) % 256 for i in range(size))).hexdigest()
constexpr Vector vectors[] = {
  {55, "ef2c1e155d3581b20c7138efc8338769cc2de66c3540e7b915ba42b9534fc707"},
  {56, "0cdb06154c885fbac764d64a77825c6bc678f7f68d6c17a260d1b3eecfc2725d"},
  {63, "daef98ff16a4e8b44b85539c70d452acb0419464b4bf07293742576e11e516f8"},
  {64, "5dfdec63aeb8e65e7e46e5014f865c7bae89164d80257b9cb976aba03dfffad2"},
  {65, "4ff8fbf375f632265b826e5393ff217329af11870268eb78dc0e2a648e71a433"},
  {255, "a1658ec23282f246369857f9b4cf41480b96c381534888b9ae8a0d110bd4c61b"},
  {4096, "63efc96be13e0c6f83e20bbb6c777017ee4eab01e9d757dee9631bc54d67f617"},
  {1048576, "e5d7a42e740e02b0dfdb16276c0717ee64a713d33ba4c3a5f6366eb2ce9dea05"},
};

std::string fragmented(std::span<const std::uint8_t> bytes, std::size_t stride) {
  nebula::cli::Sha256Digest digest;
  while (!bytes.empty()) {
    const auto count = std::min(bytes.size(), stride);
    digest.update(bytes.first(count));
    digest.update({});
    bytes = bytes.subspan(count);
  }
  return digest.finish_hex();
}

} // namespace

int main() {
  std::vector<std::uint8_t> storage(1048576 + 32);
  const auto input = std::span(storage).subspan(3);
  for (std::size_t i = 0; i < input.size(); ++i)
    input[i] = static_cast<std::uint8_t>(13 * i + 3);
  for (const auto &[size, expected] : vectors) {
    const auto data = input.first(size);
    if (nebula::cli::sha256_hex(data) != expected ||
        fragmented(data, 17) != expected || fragmented(data, 4093) != expected) {
      std::cerr << "SHA-256 vector mismatch at " << size << " bytes\n";
      return 1;
    }
  }

  // A short update can only fill an existing block or buffer a new fragment.
  // Compare that path with complete blocks at every offset and padding length.
  std::uint32_t prng = 4357;
  for (auto &byte : input) {
    prng ^= prng << 13;
    prng ^= prng >> 17;
    prng ^= prng << 5;
    byte = static_cast<std::uint8_t>(prng);
  }
  for (std::size_t offset = 0; offset < 16; ++offset) {
    for (std::size_t size = 0; size < 256; ++size) {
      const auto bytes = input.subspan(offset, size);
      const auto expected = fragmented(bytes, 31);
      if (nebula::cli::sha256_hex(bytes) != expected || fragmented(bytes, 71) != expected) {
        std::cerr << "SHA-256 split mismatch at offset " << offset << ", length " << size << '\n';
        return 1;
      }
    }
  }
  std::cout << "sha256-vectors-ok\n";
  return 0;
}
