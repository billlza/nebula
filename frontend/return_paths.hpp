#pragma once

#include "frontend/typed_ast.hpp"

#include <type_traits>
#include <variant>

namespace nebula::frontend {

inline bool block_guarantees_return(const TBlock& b);

inline bool stmt_guarantees_return(const TStmt& s) {
  return std::visit(
      [&](auto&& st) -> bool {
        using S = std::decay_t<decltype(st)>;
        if constexpr (std::is_same_v<S, TStmt::Return>) {
          return true;
        } else if constexpr (std::is_same_v<S, TStmt::If>) {
          if (st.irrefutable_match) return block_guarantees_return(st.then_body);
          if (!st.else_body.has_value()) return false;
          return block_guarantees_return(st.then_body) && block_guarantees_return(*st.else_body);
        } else if constexpr (std::is_same_v<S, TStmt::Region>) {
          return block_guarantees_return(st.body);
        } else if constexpr (std::is_same_v<S, TStmt::Unsafe>) {
          return block_guarantees_return(st.body);
        } else {
          return false;
        }
      },
      s.node);
}

inline bool block_guarantees_return(const TBlock& b) {
  for (const auto& st : b.stmts) {
    if (stmt_guarantees_return(st)) return true;
  }
  return false;
}

} // namespace nebula::frontend
