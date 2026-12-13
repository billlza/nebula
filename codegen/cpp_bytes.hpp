#pragma once

#include "codegen/constant_returns.hpp"
#include "codegen/cpp_literals.hpp"
#include "codegen/local_uses.hpp"
#include "nir/runtime_ops.hpp"

#include <cstdint>
#include <string>
#include <variant>
#include <vector>

namespace nebula::codegen::detail {

// Keep effectful operands in source order. Only a local that is never
// reassigned or passed by reference can be read after the other operands.
template <typename Emit>
std::string emit_bytes_concat_chain(const nir::Expr::Call& call, const LocalUses& uses,
                                    const FunctionSymbolMap& symbols, std::uint64_t& counter,
                                    Emit emit) {
  using nir::Expr;
  std::vector<const Expr*> pending{call.args[1].get(), call.args[0].get()};
  std::string bindings;
  std::string views;
  std::string literal;
  auto append = [&](const std::string& view) {
    if (!views.empty()) views += ", ";
    views += view;
  };
  auto flush_literal = [&] {
    if (literal.empty()) return;
    append(string_literal(literal, StringForm::View));
    literal.clear();
  };

  while (!pending.empty()) {
    const Expr* part = pending.back();
    pending.pop_back();
    if (const auto* nested = std::get_if<Expr::Call>(&part->node)) {
      if (is_direct_std_call(*nested, "bytes", "concat") && nested->args.size() == 2) {
        pending.push_back(nested->args[1].get());
        pending.push_back(nested->args[0].get());
        continue;
      }
      if (is_direct_std_call(*nested, "bytes", "from_string") && nested->args.size() == 1) {
        if (const auto* text = std::get_if<Expr::StringLit>(&nested->args.front()->node)) {
          literal += text->value;
          continue;
        }
        if (const auto* var = std::get_if<Expr::VarRef>(&nested->args.front()->node);
            var && uses.immutable_local(var->var)) {
          flush_literal();
          append(var->name);
          continue;
        }
      }
      if (const auto* symbol = constant_callee(symbols, *nested)) {
        flush_literal();
        append(symbol->accessor() + "().data");
        continue;
      }
    }
    flush_literal();
    if (const auto* var = std::get_if<Expr::VarRef>(&part->node);
        var && uses.immutable_local(var->var)) {
      append(var->name + ".data");
    } else {
      const auto name = "__nebula_bytes_part_" + std::to_string(counter++);
      bindings += "auto " + name + " = " + emit(*part) + "; ";
      append(name + ".data");
    }
  }

  if (views.empty()) {
    return literal.empty() ? "nebula::rt::Bytes{}"
                           : "nebula::rt::Bytes{" + string_literal(literal) + "}";
  }
  flush_literal();
  const auto concat = "nebula::rt::bytes_concat_views({" + views + "})";
  if (bindings.empty()) return concat;
  return "([&]() { " + bindings + "return " + concat + "; })()";
}

} // namespace nebula::codegen::detail
