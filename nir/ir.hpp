#pragma once

#include "frontend/borrow_contract.hpp"

#include "frontend/source.hpp"
#include "frontend/match_test.hpp"
#include "frontend/types.hpp"

#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::nir {

using frontend::Span;
using frontend::Ty;

struct Expr;
struct Stmt;
struct MatchExprArm;

using ExprPtr = std::unique_ptr<Expr>;
using VarId = std::uint32_t;
using MatchExprArmPtr = std::unique_ptr<MatchExprArm>;

enum class PrefixKind : std::uint8_t { Shared, Unique, Heap, Promote };
enum class UnaryOp : std::uint8_t { Not };
enum class BinOp : std::uint8_t {
  Add,
  Sub,
  Mul,
  Div,
  Mod,
  Eq,
  Ne,
  Lt,
  Lte,
  Gt,
  Gte,
  And,
  Or,
};
enum class CallKind : std::uint8_t { Direct, Indirect };

struct Expr {
  struct IntLit {
    std::int64_t value = 0;
  };
  struct BoolLit {
    bool value = false;
  };
  struct FloatLit {
    double value = 0.0;
  };
  struct StringLit {
    std::string value;
  };
  struct VarRef {
    VarId var{};
    std::string name;
    std::optional<frontend::QualifiedName> top_level_symbol;
  };
  struct Closure {
    frontend::QualifiedName target;
    std::vector<ExprPtr> captures;
    // Empty for an ordinary value closure. Otherwise one mode per capture.
    std::vector<frontend::CaptureMode> modes;
    bool scoped() const { return has_capture_loans(modes); }
    frontend::CaptureMode mode(std::size_t index) const {
      return !modes.empty() ? modes.at(index) : frontend::CaptureMode::Snapshot;
    }
  };
  struct Call {
    std::string callee;
    std::optional<frontend::QualifiedName> resolved_callee;
    std::vector<ExprPtr> args;
    std::vector<bool> args_ref;
    CallKind kind = CallKind::Direct;
    VarId callee_var{};
    bool host_callback = false;
    // Only a postfix ? consumes this call's result before it can escape.
    bool immediate_try = false;
  };
  struct FieldRef {
    VarId base_var{};
    std::string base_name;
    std::string field;
  };
  struct TempFieldRef {
    ExprPtr base;
    std::string field;
  };
  struct EnumIsVariant {
    ExprPtr subject;
    std::optional<frontend::QualifiedName> enum_name;
    std::string variant_name;
    std::uint32_t variant_index = 0;
  };
  struct EnumPayload {
    ExprPtr subject;
    std::optional<frontend::QualifiedName> enum_name;
    std::string variant_name;
    std::uint32_t variant_index = 0;
  };
  struct Construct {
    std::string type_name;
    std::optional<frontend::QualifiedName> resolved_type;
    std::optional<std::string> variant_name;
    std::optional<std::uint32_t> variant_index;
    std::vector<ExprPtr> args;
  };
  struct Binary {
    BinOp op{};
    ExprPtr lhs;
    ExprPtr rhs;
  };
  struct Unary {
    UnaryOp op{};
    ExprPtr inner;
  };
  struct Prefix {
    PrefixKind kind{};
    ExprPtr inner;
  };
  struct Await {
    ExprPtr inner;
  };
  struct Match {
    struct Binding {
      VarId var{};
      std::string name;
      Ty ty = Ty::Unknown();
      Span span{};
    };
    struct ProjectedBinding {
      std::size_t source = 0;
      Binding binding;
    };
    struct Arm : frontend::MatchTest {
      std::vector<ProjectedBinding> bindings;
      ExprPtr value;
      ExprPtr guard{};
    };

    ExprPtr subject;
    std::vector<MatchExprArmPtr> arms;
    bool exhaustive = false;
  };

  Span span{};
  Ty ty = Ty::Unknown();
  std::variant<IntLit, BoolLit, FloatLit, StringLit, VarRef, Closure, Call, FieldRef, TempFieldRef,
               EnumIsVariant, EnumPayload, Construct, Binary, Unary, Prefix, Await, Match>
      node;

  Expr();
};

struct MatchExprArm : Expr::Match::Arm {};

// Construct the variant after the owned MatchExprArm is complete.
inline Expr::Expr() : node(IntLit{}) {}

struct Block {
  Span span{};
  std::vector<Stmt> stmts;
  bool shares_borrow_scope = false;
};

struct Stmt {
  struct Declare {
    VarId var{};
    std::string name;
    Ty ty = Ty::Unknown();
  };
  struct Let {
    VarId var{};
    std::string name;
    Ty ty = Ty::Unknown();
    ExprPtr value;
    bool is_ref = false;
    bool shared = false;
  };
  struct Return {
    ExprPtr value;
  };
  struct ExprStmt {
    ExprPtr expr;
  };
  struct AssignVar {
    VarId var{};
    std::string name;
    Ty ty = Ty::Unknown();
    ExprPtr value;
    // Initializers of a deferred result are mutually exclusive. There is
    // no previous value in the slot on any path reaching an initializer.
    bool initializes = false;
  };
  struct AssignField {
    VarId base_var{};
    std::string base_name;
    std::string field;
    Ty ty = Ty::Unknown();
    ExprPtr value;
  };
  struct Region {
    std::string name;
    Block body;
  };
  struct Unsafe {
    Block body;
  };
  struct If {
    ExprPtr cond;
    Block then_body;
    std::optional<Block> else_body;
  };
  struct For {
    VarId var{};
    std::string var_name;
    Ty var_ty = Ty::Int();
    ExprPtr start;
    ExprPtr end;
    Block body;
  };
  struct While {
    ExprPtr cond;
    Block body;
  };
  struct Break {};
  struct Continue {};

  Span span{};
  std::vector<std::string> annotations;
  std::variant<Declare, Let, Return, ExprStmt, AssignVar, AssignField, Region, Unsafe, If, For,
               While, Break, Continue>
      node;

  Stmt() : node(Declare{}) {}
};

struct Param {
  Span span{};
  VarId var{};
  bool is_ref = false;
  std::string name;
  Ty ty = Ty::Unknown();
  bool shared = false;
  bool shared_capture = false;
};

struct Field {
  Span span{};
  std::string name;
  Ty ty = Ty::Unknown();
  bool is_ref = false;
  bool shared = false;
};

struct Variant {
  Span span{};
  std::string name;
  Ty payload = Ty::Unknown();
};

struct Function {
  frontend::BorrowContract borrows;
  bool has_local_refs = false;
  Span span{};
  std::vector<std::string> annotations;
  std::string name;
  frontend::QualifiedName qualified_name;
  std::vector<std::string> type_params;
  std::vector<Param> params;
  Ty ret = Ty::Void();
  bool is_async = false;
  bool is_extern = false;
  std::optional<Block> body;
};

struct StructDef {
  Span span{};
  std::vector<std::string> annotations;
  std::string name;
  frontend::QualifiedName qualified_name;
  std::vector<std::string> type_params;
  std::vector<Field> fields;
};

struct EnumDef {
  Span span{};
  std::vector<std::string> annotations;
  std::string name;
  frontend::QualifiedName qualified_name;
  std::vector<std::string> type_params;
  std::vector<Variant> variants;
};

struct Item {
  Span span{};
  std::variant<Function, StructDef, EnumDef> node;
};

struct Program {
  std::optional<std::string> package_name;
  std::optional<std::string> module_name;
  std::vector<std::string> imports;
  std::vector<Item> items;
};

inline std::string qualified_identity(const std::optional<frontend::QualifiedName>& name,
                                      std::string_view fallback = {}) {
  if (name.has_value() && !name->empty()) return name->display_name();
  return std::string(fallback);
}

inline std::string qualified_identity(const frontend::QualifiedName& name,
                                      std::string_view fallback = {}) {
  if (!name.empty()) return name.display_name();
  return std::string(fallback);
}

inline std::string function_identity(const Function& fn) {
  return qualified_identity(fn.qualified_name, fn.name);
}

inline std::string call_target_identity(const Expr::Call& call) {
  return qualified_identity(call.resolved_callee, call.callee);
}

inline std::string varref_target_identity(const Expr::VarRef& ref) {
  return qualified_identity(ref.top_level_symbol, ref.name);
}

inline std::string type_identity(const std::optional<frontend::QualifiedName>& name,
                                 std::string_view fallback = {}) {
  return qualified_identity(name, fallback);
}

inline std::string type_identity(const frontend::Ty& ty) {
  return qualified_identity(ty.qualified_name, ty.name);
}

inline std::string defined_type_identity(const StructDef& def) {
  return qualified_identity(def.qualified_name, def.name);
}

inline std::string defined_type_identity(const EnumDef& def) {
  return qualified_identity(def.qualified_name, def.name);
}

inline std::string construct_type_identity(const Expr::Construct& construct) {
  return qualified_identity(construct.resolved_type, construct.type_name);
}

} // namespace nebula::nir
