#pragma once

#include "frontend/types.hpp"

#include <cstddef>
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace nebula::frontend {

// Source zero is the subject. Step i produces source i+1 from an earlier
// source. A variant test dominates all uses of its payload. Sibling fields
// can therefore resume at their common parent without evaluating it again.
struct MatchTest {
  enum class Kind : std::uint8_t { Field, Bool, EnumVariant };
  struct Step {
    Kind kind;
    std::size_t source;
    std::string name;
    std::uint32_t choice; // variant ordinal, or 0 for true and 1 for false
    Ty ty;                // projected field or payload type
    Span span;
  };
  Span span{};
  std::vector<Step> steps;

  bool has_tests() const {
    for (const auto& step : steps) {
      if (step.kind != Kind::Field) return true;
    }
    return false;
  }

  const Ty& source_type(std::size_t source, const Ty& subject) const {
    return source == 0 ? subject : steps.at(source - 1).ty;
  }
};

// Only materialize projections leading to a test or binding. In particular
// a zero-payload tag and an ignored generic Void payload have no value to read.
inline std::vector<bool> match_value_uses(const auto& arm, bool testing) {
  std::vector<bool> needed(arm.steps.size() + 1);
  for (const auto& binding : arm.bindings) needed.at(binding.source) = true;
  for (std::size_t i = arm.steps.size(); i != 0; --i) {
    const auto& step = arm.steps[i - 1];
    if (needed[i] || (testing && step.kind != MatchTest::Kind::Field)) {
      needed.at(step.source) = true;
    }
  }
  return needed;
}

// The CFG and native emitter use the same short-circuit order. A failed test
// transfers directly to the next arm. No user guard runs while projecting.
template <typename Value>
std::vector<Value> project_match(const auto& arm, Value subject, bool testing,
                                 const auto& field, const auto& variant, const auto& boolean) {
  const auto needed = match_value_uses(arm, testing);
  std::vector<Value> values(needed.size());
  values[0] = std::move(subject);
  for (std::size_t i = 0; i < arm.steps.size(); ++i) {
    const auto& step = arm.steps[i];
    const auto& input = values.at(step.source);
    const bool read = needed[i + 1];
    switch (step.kind) {
      case MatchTest::Kind::Field:
        if (read) values[i + 1] = field(input, step);
        break;
      case MatchTest::Kind::EnumVariant:
        if (testing || read) values[i + 1] = variant(input, step, testing, read);
        break;
      case MatchTest::Kind::Bool:
        if (testing) boolean(input, step);
        break;
    }
  }
  return values;
}

} // namespace nebula::frontend
