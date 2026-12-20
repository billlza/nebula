#pragma once

#include "frontend/types.hpp"

#include <cstdint>
#include <string>
#include <vector>

namespace nebula::frontend {

// A pattern has a single path through unary enum payloads. Each projection
// requires its own successful tag test before the payload can be inspected.
// The terminal test works on the innermost value. Only its payload can bind.
struct MatchProjection {
  std::string variant_name;
  std::uint32_t variant_index = 0;
  Ty payload_ty = Ty::Unknown();
  Span span{};
};

struct MatchTest {
  enum class Kind : std::uint8_t { Wildcard, Bool, EnumVariant };

  std::vector<MatchProjection> projections;
  Kind kind = Kind::Wildcard;
  Span span{};
  bool bool_value = false;
  std::string variant_name;
  std::uint32_t variant_index = 0;
  Ty payload_ty = Ty::Unknown();
};

} // namespace nebula::frontend
