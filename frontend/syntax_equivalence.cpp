#include "frontend/format.hpp"

#include <algorithm>
#include <bit>
#include <cstdint>
#include <memory>
#include <optional>
#include <type_traits>
#include <variant>
#include <vector>

namespace nebula::frontend {
namespace {

// Compare the parsed tree, not its printed form. The printer itself may have
// lost information. No generic node fallback: a new variant needs an explicit
// definition of what the formatter must preserve.
struct Syntax {
  template <typename T>
  static bool same(const std::vector<T> &a, const std::vector<T> &b) {
    return a.size() == b.size() && std::equal(a.begin(), a.end(), b.begin(),
                                              [](const T &x, const T &y) { return same(x, y); });
  }

  template <typename T>
  static bool same(const std::optional<T> &a, const std::optional<T> &b) {
    return a.has_value() == b.has_value() && (!a || same(*a, *b));
  }

  template <typename T>
  static bool same(const std::unique_ptr<T> &a, const std::unique_ptr<T> &b) {
    return a ? b && same(*a, *b) : !b;
  }

  template <typename... Ts>
  static bool same(const std::variant<Ts...> &a, const std::variant<Ts...> &b) {
    return std::visit([&](const auto &x) {
      const auto *y = std::get_if<std::decay_t<decltype(x)>>(&b);
      return y && same(x, *y);
    }, a);
  }

  static bool same(const Type &a, const Type &b) {
    return a.name == b.name && a.lifetimes == b.lifetimes && a.is_unsafe_callable == b.is_unsafe_callable &&
           same(a.args, b.args) && same(a.callable_params, b.callable_params) &&
           a.callable_params_ref == b.callable_params_ref && same(a.callable_ret, b.callable_ret);
  }
  static bool same(const Param &a, const Param &b) {
    return a.name == b.name && a.is_ref == b.is_ref && a.shared == b.shared && a.lifetime == b.lifetime && same(a.type, b.type);
  }
  static bool same(const Field &a, const Field &b) {
    return a.name == b.name && a.shared == b.shared && a.lifetime == b.lifetime &&
           a.self_path == b.self_path && same(a.type, b.type);
  }
  static bool same(const Variant &a, const Variant &b) {
    return a.name == b.name && same(a.payload, b.payload);
  }
  static bool same(const StructBindingField &a, const StructBindingField &b) {
    return a.name == b.name && same(a.value, b.value);
  }

  static bool same(const Expr &a, const Expr &b) { return same(a.node, b.node); }
  static bool same(const Expr::IntLit &a, const Expr::IntLit &b) { return a.value == b.value; }
  static bool same(const Expr::FloatLit &a, const Expr::FloatLit &b) {
    return std::bit_cast<std::uint64_t>(a.value) == std::bit_cast<std::uint64_t>(b.value);
  }
  static bool same(const Expr::BoolLit &a, const Expr::BoolLit &b) { return a.value == b.value; }
  static bool same(const Expr::StringLit &a, const Expr::StringLit &b) {
    return a.value == b.value;
  }
  static bool same(const Expr::Name &a, const Expr::Name &b) { return a.ident == b.ident; }
  static bool same(const Expr::Closure &a, const Expr::Closure &b) {
    return same(a.function, b.function);
  }
  static bool same(const Expr::Call &a, const Expr::Call &b) {
    return a.callee == b.callee && same(a.interface_type, b.interface_type) && same(a.args, b.args);
  }
  static bool same(const Expr::Field &a, const Expr::Field &b) {
    return a.field == b.field && same(a.base, b.base);
  }
  static bool same(const Expr::MethodCall &a, const Expr::MethodCall &b) {
    return a.method == b.method && same(a.base, b.base) && same(a.args, b.args);
  }
  static bool same(const Expr::Binary &a, const Expr::Binary &b) {
    // The parser accepts a long left-associative chain without nesting.
    // Follow that spine iteratively during the formatter's round trip too.
    const auto *x = &a;
    const auto *y = &b;
    while (x->op == y->op && same(x->rhs, y->rhs)) {
      const auto *next = x->lhs ? std::get_if<Expr::Binary>(&x->lhs->node) : nullptr;
      if (!next) return same(x->lhs, y->lhs);
      if (!y->lhs) return false;
      y = std::get_if<Expr::Binary>(&y->lhs->node);
      if (!y) return false;
      x = next;
    }
    return false;
  }
  static bool same(const Expr::Unary &a, const Expr::Unary &b) {
    return a.op == b.op && same(a.inner, b.inner);
  }
  static bool same(const Expr::Prefix &a, const Expr::Prefix &b) {
    return a.kind == b.kind && same(a.inner, b.inner);
  }
  static bool same(const Expr::Try &a, const Expr::Try &b) { return same(a.inner, b.inner); }
  static bool same(const Expr::Await &a, const Expr::Await &b) { return same(a.inner, b.inner); }
  static bool same(const Expr::Match &a, const Expr::Match &b) {
    return same(a.subject, b.subject) && same(a.arms, b.arms);
  }

  static bool same(const Pattern &a, const Pattern &b) { return same(a.node, b.node); }
  static bool same(const Pattern::Wildcard &, const Pattern::Wildcard &) { return true; }
  static bool same(const Pattern::BoolLit &a, const Pattern::BoolLit &b) {
    return a.value == b.value;
  }
  static bool same(const Pattern::Variant &a, const Pattern::Variant &b) {
    return a.name == b.name && a.parentheses == b.parentheses && same(a.payload, b.payload);
  }
  static bool same(const Pattern::Binding &a, const Pattern::Binding &b) { return a.name == b.name; }
  static bool same(const Pattern::Struct &a, const Pattern::Struct &b) {
    return same(a.fields, b.fields);
  }
  static bool same(const MatchExprArm &a, const MatchExprArm &b) {
    return same(a.pattern, b.pattern) && same(a.guard, b.guard) && same(a.value, b.value);
  }
  static bool same(const MatchArm &a, const MatchArm &b) {
    return same(a.pattern, b.pattern) && same(a.guard, b.guard) && same(a.body, b.body);
  }

  static bool same(const Block &a, const Block &b) { return same(a.stmts, b.stmts); }
  static bool same(const Stmt &a, const Stmt &b) {
    return a.annotations == b.annotations && same(a.node, b.node);
  }
  static bool same(const Stmt::Let &a, const Stmt::Let &b) {
    return a.is_ref == b.is_ref && a.shared == b.shared && a.name == b.name && same(a.value, b.value);
  }
  static bool same(const Stmt::LetStruct &a, const Stmt::LetStruct &b) {
    return same(a.pattern, b.pattern) && same(a.value, b.value);
  }
  static bool same(const Stmt::Return &a, const Stmt::Return &b) {
    return same(a.value, b.value);
  }
  static bool same(const Stmt::ExprStmt &a, const Stmt::ExprStmt &b) {
    return same(a.expr, b.expr);
  }
  static bool same(const Stmt::AssignVar &a, const Stmt::AssignVar &b) {
    return a.name == b.name && same(a.value, b.value);
  }
  static bool same(const Stmt::AssignField &a, const Stmt::AssignField &b) {
    return a.base == b.base && a.field == b.field && same(a.value, b.value);
  }
  static bool same(const Stmt::Region &a, const Stmt::Region &b) {
    return a.name == b.name && same(a.body, b.body);
  }
  static bool same(const Stmt::Unsafe &a, const Stmt::Unsafe &b) { return same(a.body, b.body); }
  static bool same(const Stmt::If &a, const Stmt::If &b) {
    return same(a.cond, b.cond) && same(a.then_body, b.then_body) &&
           same(a.else_body, b.else_body);
  }
  static bool same(const Stmt::For &a, const Stmt::For &b) {
    return a.var == b.var && same(a.start, b.start) && same(a.end, b.end) &&
           same(a.body, b.body);
  }
  static bool same(const Stmt::While &a, const Stmt::While &b) {
    return same(a.cond, b.cond) && same(a.body, b.body);
  }
  static bool same(const Stmt::Break &, const Stmt::Break &) { return true; }
  static bool same(const Stmt::Continue &, const Stmt::Continue &) { return true; }
  static bool same(const Stmt::Match &a, const Stmt::Match &b) {
    return same(a.subject, b.subject) && same(a.arms, b.arms);
  }

  static bool same(const UiProp &a, const UiProp &b) {
    return a.name == b.name && same(a.value, b.value);
  }
  static bool same(const UiNode &a, const UiNode &b) { return same(a.node, b.node); }
  static bool same(const UiNode::View &a, const UiNode::View &b) {
    return a.component == b.component && same(a.props, b.props) &&
           same(a.children, b.children);
  }
  static bool same(const UiNode::If &a, const UiNode::If &b) {
    return same(a.cond, b.cond) && same(a.then_children, b.then_children);
  }
  static bool same(const UiNode::For &a, const UiNode::For &b) {
    return a.var == b.var && same(a.iterable, b.iterable) && same(a.body, b.body);
  }

  static bool same(const Outlives &a, const Outlives &b) {
    return a.longer == b.longer && a.shorter == b.shorter;
  }
  static bool same(const Constraint &a, const Constraint &b) {
    return a.parameter == b.parameter && same(a.interface_type, b.interface_type);
  }
  static bool same(const Interface &a, const Interface &b) {
    return a.annotations == b.annotations && a.name == b.name && a.type_params == b.type_params &&
           same(a.requirements, b.requirements);
  }
  static bool same(const Implementation &a, const Implementation &b) {
    return a.annotations == b.annotations && same(a.interface_type, b.interface_type) &&
           same(a.methods, b.methods);
  }
  static bool same(const CaptureLoan &a, const CaptureLoan &b) {
    return a.name == b.name && a.shared == b.shared;
  }
  static bool same(const Function &a, const Function &b) {
    if (!same(a.capture_loans, b.capture_loans)) return false;
    return a.annotations == b.annotations && a.name == b.name &&
           a.type_params == b.type_params && a.is_async == b.is_async &&
           a.lifetimes == b.lifetimes && a.result_lifetime == b.result_lifetime &&
           a.returns_ref == b.returns_ref && a.returns_shared == b.returns_shared &&
           same(a.outlives, b.outlives) &&
           a.is_extern == b.is_extern && same(a.params, b.params) &&
           same(a.return_type, b.return_type) && same(a.constraints, b.constraints) && same(a.body, b.body);
  }
  static bool same(const Struct &a, const Struct &b) {
    return a.annotations == b.annotations && a.name == b.name &&
           a.lifetimes == b.lifetimes && a.type_params == b.type_params && same(a.fields, b.fields);
  }
  static bool same(const Enum &a, const Enum &b) {
    return a.annotations == b.annotations && a.name == b.name &&
           a.type_params == b.type_params && same(a.variants, b.variants);
  }
  static bool same(const Ui &a, const Ui &b) {
    return a.annotations == b.annotations && a.name == b.name && same(a.params, b.params) &&
           same(a.body, b.body);
  }
  static bool same(const Item &a, const Item &b) { return same(a.node, b.node); }
};

} // namespace

bool same_program_syntax(const Program &a, const Program &b) {
  return a.package_name == b.package_name && a.module_name == b.module_name &&
         a.imports == b.imports && Syntax::same(a.items, b.items);
}

} // namespace nebula::frontend
