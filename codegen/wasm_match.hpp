#pragma once

#include "codegen/wasm_binary.hpp"
#include "nir/ir.hpp"

#include <algorithm>
#include <cstdint>
#include <string_view>
#include <unordered_map>

namespace nebula::codegen::wasm {

// Private enum values are ordinals. Only code in this module can produce one.
// A tag with a payload would require a different representation for the whole enum.
class ScalarTypes {
  using Ty = frontend::Ty;
  using Span = frontend::Span;
  std::unordered_map<frontend::QualifiedName, const nir::EnumDef *, frontend::QualifiedNameHash>
    tags_;

public:
  explicit ScalarTypes(const nir::Program &program) {
    for (const auto &item : program.items) {
      const auto *def = std::get_if<nir::EnumDef>(&item.node);
      if (!def || !def->type_params.empty() || def->variants.empty() ||
          !std::ranges::all_of(def->variants, [](const auto &variant) {
            return variant.payload.kind == Ty::Kind::Void;
          }))
        continue;
      if (!tags_.emplace(def->qualified_name, def).second)
        throw Rejection{def->span, "ambiguous enum identity"};
    }
  }

  const nir::EnumDef &definition(const Ty &ty, const Span &span) const {
    if (ty.kind == Ty::Kind::Enum && ty.qualified_name && ty.type_args.empty()) {
      const auto it = tags_.find(*ty.qualified_name);
      if (it != tags_.end())
        return *it->second;
    }
    throw Rejection{span, "expected a non-generic enum with no payloads"};
  }

  Type scalar(const Ty &ty, const Span &span) const {
    switch (ty.kind) {
    case Ty::Kind::Int:
      return Type::I64;
    case Ty::Kind::Bool:
      return Type::I32;
    case Ty::Kind::Float:
      return Type::F64;
    case Ty::Kind::Enum:
      definition(ty, span);
      return Type::I64;
    default:
      throw Rejection{span, "expected a scalar value or a payload-free enum"};
    }
  }

  void tag(Writer &code, const Ty &ty, std::uint32_t index, std::string_view name,
           const Span &span) const {
    const auto &variants = definition(ty, span).variants;
    if (index >= variants.size() || variants[index].name != name)
      throw Rejection{span, "inconsistent enum variant"};
    code.integer(index);
  }
};

// Evaluate the subject once, then branch out of the result block on the
// first selected arm. The guard runs only after its pattern succeeds.
inline void emit_match(Writer &code, const ScalarTypes &types, const nir::Expr::Match &match,
                       Type result, std::size_t subject, const frontend::Span &span,
                       const auto &emit) {
  if (!match.exhaustive || match.arms.empty())
    throw Rejection{span, "expected an exhaustive match"};
  emit(*match.subject);
  code.indexed(Op::Set, subject);
  code.begin(Op::Block, result);
  const auto &ty = match.subject->ty;
  for (const auto &arm : match.arms) {
    if (!arm->bindings.empty() || arm->steps.size() > 1)
      throw Rejection{arm->span, "pattern projections require aggregate storage"};
    if (arm->steps.empty()) {
      code.boolean(true);
    } else {
      const auto &test = arm->steps.front();
      using Kind = frontend::MatchTest::Kind;
      code.indexed(Op::Get, subject);
      if (test.source != 0)
        throw Rejection{test.span, "expected a test of the match subject"};
      if (test.kind == Kind::Bool && ty.kind == frontend::Ty::Kind::Bool && test.choice < 2) {
        if (test.choice == 1)
          code.op(Op::Eqz);
      } else if (test.kind == Kind::EnumVariant) {
        types.tag(code, ty, test.choice, test.name, test.span);
        code.op(Op::I64Eq);
      } else {
        throw Rejection{test.span, "unsupported match pattern"};
      }
    }
    code.begin(Op::If);
    if (arm->guard) {
      emit(*arm->guard);
      code.begin(Op::If);
    }
    emit(*arm->value);
    code.indexed(Op::Br, arm->guard ? 2 : 1);
    if (arm->guard)
      code.op(Op::End);
    code.op(Op::End);
  }
  // Core validation does not infer coverage from a sequence of tests.
  code.op(Op::Trap);
  code.op(Op::End);
}

} // namespace nebula::codegen::wasm
