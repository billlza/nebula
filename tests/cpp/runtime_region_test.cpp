#include "runtime/region_allocator.hpp"

#include <cstdio>
#include <limits>
#include <stdexcept>

namespace {
struct Resource {
  int& open;
  explicit Resource(int& count) : open(count) { ++open; }
  ~Resource() { --open; }
};

void require(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}

void check() {
  Region arena(128);
  int* first = arena.make<int>(42);
  const auto before = arena.blocks.back().off;
  bool failed = false;
  try {
    (void)arena.alloc(std::numeric_limits<std::size_t>::max(), 1);
  } catch (const std::bad_alloc&) {
    failed = true;
  }
  require(failed, "impossible allocation was accepted");
  require(arena.blocks.back().off == before && *first == 42, "failure changed live storage");
  const auto aligned = reinterpret_cast<std::uintptr_t>(arena.alloc(1, 256));
  require(aligned % 256 == 0 && *first == 42, "aligned allocation after failure");
  int open = 0;
  {
    Region source;
    Region destination;
    source.make<Resource>(open);
    destination.make<Resource>(open);
    destination = std::move(source);
    require(open == 1, "move assignment lost cleanup of previous region");
  }
  require(open == 0, "region leaked a resource");
}
} // namespace

int main() {
  try {
    check();
    return 0;
  } catch (const std::exception& ex) {
    std::fprintf(stderr, "%s\n", ex.what());
    return 1;
  }
}
