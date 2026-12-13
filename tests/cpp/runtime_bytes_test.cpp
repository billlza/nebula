#include "runtime/bytes.hpp"

#include <iostream>
#include <string>
#include <string_view>
#include <utility>

namespace {

using namespace nebula::rt;

template <std::size_t... Index>
Bytes repeat(const Bytes& block, std::index_sequence<Index...>) {
  return bytes_concat_all((static_cast<void>(Index), block)...);
}

bool verify_concatenation() {
  const Bytes block = bytes_from_string(std::string("a\0b", 3));
  const std::string_view empty;
  const std::string_view tail("x\0", 2);
  auto joined = bytes_concat_views({empty, block.data, tail, block.data, empty});
  if (joined.data != std::string("a\0bx\0a\0b", 8)) return false;
  joined.data.front() = 'z';
  if (block.data.front() != 'a') return false;
  if (!bytes_is_empty(bytes_concat_all()) || !bytes_is_empty(bytes_concat_views({}))) return false;
  if (!bytes_equal(block, bytes_concat(Bytes{}, block))) return false;
  if (!bytes_equal(block, bytes_concat(block, Bytes{}))) return false;

  // Earlier generated translation units pass Bytes objects to the variadic API.
  const Bytes many = repeat(block, std::make_index_sequence<300>{});
  if (bytes_len(many) != 900) return false;
  std::string expected;
  for (int i = 0; i < 300; ++i) expected.append(block.data);
  return bytes_equal_string(many, expected) && bytes_to_string(many) == expected;
}

bool verify_string_values() {
  const auto borrowed = &bytes_to_string;
  for (const auto length : {0, 7, 23, 4096}) {
    std::string expected;
    for (int i = 0; i < length; ++i) expected.push_back(static_cast<char>(i));
    Bytes named = bytes_from_string(expected);
    const auto snapshot = bytes_to_string_value(named);
    if (named.data != expected || borrowed(named) != expected) return false;
    named.data.append("!");
    if (snapshot != expected) return false;
    if (bytes_to_string_value(bytes_from_string(expected)) != expected) return false;
    const Bytes frozen = bytes_from_string(expected);
    if (bytes_to_string_value(frozen) != expected || frozen.data != expected) return false;
  }
  return true;
}

bool verify_view_slices() {
  std::string data;
  for (int i = 0; i < 256; ++i) data.push_back(static_cast<char>(i));
  const std::string_view input(data);
  const std::string_view empty;
  for (std::size_t end = 0; end <= input.size(); ++end) {
    const auto prefix = input.substr(0, end);
    std::string expected(prefix);
    expected.append(prefix);
    // Use the same backing store for overlapping, repeated and empty views.
    for (std::size_t split = 0; split <= end; ++split) {
      const auto left = prefix.substr(0, split);
      const auto right = prefix.substr(split);
      const auto joined = join_string_views({empty, left, right, empty, prefix, empty});
      if (joined != expected) return false;
    }
  }
  return true;
}

} // namespace

int main() {
  if (!verify_string_values()) {
    std::cerr << "byte conversion changed a named input or returned different content\n";
    return 1;
  }
  if (!verify_concatenation() || !verify_view_slices()) {
    std::cerr << "byte concatenation changed the source, length or content\n";
    return 1;
  }
  return 0;
}
