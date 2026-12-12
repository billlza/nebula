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

} // namespace

int main() {
  if (!verify_concatenation()) {
    std::cerr << "byte concatenation changed the source, length or content\n";
    return 1;
  }
  return 0;
}
