#include "frontend/external_contract.hpp"
#include "passes/call_target_resolver.hpp"
#include "passes/dead_code_elim.hpp"
#include "passes/escape_analysis.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <string>
#include <string_view>

namespace {
using namespace nebula::nir;
using namespace nebula::passes;

void require(bool condition, std::string_view message) {
  if (!condition) {
    std::cerr << "NIR analysis: " << message << '\n';
    std::exit(EXIT_FAILURE);
  }
}

template <typename T> ExprPtr expr(T node) {
  auto value = std::make_unique<Expr>();
  value->node = std::move(node);
  return value;
}

ExprPtr var(VarId id) { return expr(Expr::VarRef{id, "value", std::nullopt}); }

template <typename T> void append(Block &block, T stmt) {
  block.stmts.emplace_back().node = std::move(stmt);
}

Function &function(Program &program, std::string name) {
  auto &fn = std::get<Function>(program.items.emplace_back().node);
  fn.name = std::move(name);
  fn.body.emplace();
  return fn;
}

const Expr::Call *add_call(Block &block, VarId id) {
  Expr::Call call;
  call.kind = CallKind::Indirect;
  call.callee_var = id;
  auto value = expr(std::move(call));
  const auto *site = &std::get<Expr::Call>(value->node);
  append(block, Stmt::ExprStmt{std::move(value)});
  return site;
}

void check_call_targets() {
  Program p;
  function(p, "target");
  auto &body = *function(p, "caller").body;
  const auto ty = Ty::Callable({}, Ty::Void());
  auto target = [] { return expr(Expr::VarRef{0, "target", std::nullopt}); };
  append(body, Stmt::Let{1, "fn", ty, target()});
  append(body, Stmt::Let{2, "alias", ty, var(1)});
  const auto *first = add_call(body, 1);
  Block then_body;
  append(then_body, Stmt::AssignVar{1, "fn", ty, target()});
  append(body, Stmt::If{expr(Expr::BoolLit{true}), std::move(then_body), std::nullopt});
  const auto *reassigned = add_call(body, 1);
  const auto *unchanged = add_call(body, 2);
  Block loop;
  const auto *revisited = add_call(loop, 2);
  append(loop, Stmt::AssignVar{2, "alias", ty, var(1)});
  append(loop, Stmt::Continue{});
  append(body, Stmt::While{expr(Expr::BoolLit{true}), std::move(loop)});
  const auto *after_loop = add_call(body, 2);

  const auto resolution = run_call_target_resolver(p);
  const auto &sites = resolution.by_function.at("caller").by_call;
  require(sites.size() == 5, "reachable calls must be recorded even without parameters");
  require(sites.at(first).callee == "target", "initial callable should be known");
  require(!sites.at(reassigned).is_known(), "one-sided reassignment must invalidate target");
  require(sites.at(unchanged).callee == "target", "unchanged alias lost at branch join");
  require(!sites.at(revisited).is_known(), "back edge must invalidate earlier observations");
  require(!sites.at(after_loop).is_known(), "loop-carried reassignment must survive exit");
  const auto result = run_escape_analysis(p, resolution);
  const auto &summary = result.by_function.at("caller");
  require(summary.param_may_escape.empty() && summary.return_depends_on_param.empty() &&
            summary.param_escape_unknown.empty(),
          "parameterless summary shape");
}

void check_escape_dependencies() {
  Program p;
  auto &fn = function(p, "compute");
  fn.ret = Ty::Int();
  for (VarId i = 1; i <= 3; ++i)
    fn.params.push_back(Param{{}, i, false, "p", Ty::Int()});
  auto &body = *fn.body;
  append(body, Stmt::Let{4, "state", Ty::Int(), var(3)});
  append(body, Stmt::AssignVar{4, "state", Ty::Int(), var(1)});
  Block loop;
  append(loop,
         Stmt::AssignVar{4, "state", Ty::Int(), expr(Expr::Binary{BinOp::Add, var(4), var(2)})});
  append(body, Stmt::While{expr(Expr::BoolLit{true}), std::move(loop)});
  append(body, Stmt::Return{var(4)});
  append(body, Stmt::Return{var(3)}); // Unreachable.
  const auto targets = run_call_target_resolver(p);
  for (auto profile : {EscapeAnalysisProfile::Fast, EscapeAnalysisProfile::Deep}) {
    auto analysis = run_escape_analysis(p, targets, {profile});
    const auto &summary = analysis.by_function.at("compute");
    const std::vector<bool> expected{true, true, false};
    require(summary.return_depends_on_param == expected, "overwritten or loop-carried dependency");
    require(summary.param_may_escape == expected, "incorrect return escape");
    require(summary.param_escape_unknown == std::vector<bool>(3, false), "unexpected unknown");
  }
}

void check_external_contracts() {
  using namespace nebula::frontend;
  const auto largest = std::numeric_limits<std::size_t>::max();
  const auto maximum = std::to_string(largest);
  require(parse_external_contract_index(maximum) == largest, "lost maximum valid index");
  require(!parse_external_contract_index(maximum + "0"), "overflowed index accepted");

  const auto valid = parse_external_escape_contract(
      {"param00_noescape", "param1_may_escape", "param2_escape_unknown", "returns_param1"}, 3);
  require(valid.errors.empty() && valid.has_annotations && valid.has_return_contract,
          "valid external annotation rejected");
  require(valid.param_states == std::vector{ExternalEscapeState::NoEscape,
                                            ExternalEscapeState::MayEscape,
                                            ExternalEscapeState::Unknown},
          "parameter contracts changed meaning");
  require(valid.return_depends_on_param == std::vector<bool>{false, true, false},
          "wrong return dependency");
  for (const auto &annotation : {"param_noescape", "param1a_may_escape", "param-1_escape_unknown",
                                 "returns_param", "returns_param000000000000000000000009",
                                 "param18446744073709551616_noescape"}) {
    const auto invalid = parse_external_escape_contract({annotation}, 1);
    require(invalid.errors.size() == 1 && invalid.errors[0].find(annotation) != std::string::npos,
            "incorrect malformed contract diagnostic");
    require(invalid.param_states[0] == ExternalEscapeState::Unspecified &&
                !invalid.return_depends_on_param[0],
            "invalid index aliased another parameter");
  }
}

void check_cascading_dead_bindings() {
  Program p;
  auto &body = *function(p, "dead").body;
  append(body, Stmt::Let{1, "live", Ty::Int(), expr(Expr::IntLit{3})});
  append(body, Stmt::Let{2, "unused", Ty::Int(), var(1)});
  Block nested;
  constexpr VarId end = 2048;
  for (VarId i = 3; i <= end; ++i) {
    append(nested, Stmt::Let{i, "chain", Ty::Int(),
                             expr(Expr::Binary{BinOp::Add, var(i - 1), var(i - 1)})});
  }
  append(body, Stmt::If{expr(Expr::BoolLit{true}), std::move(nested), std::nullopt});
  Expr::Call effect;
  effect.callee = "effect";
  effect.args.push_back(var(1));
  append(body, Stmt::Let{end + 1, "effect", Ty::Int(), expr(std::move(effect))});
  append(body, Stmt::Let{end + 2, "unused_result", Ty::Int(), var(end + 1)});
  require(run_dead_code_elim(p).removed_bindings == end, "dead chain or repeated operand count");
  require(body.stmts.size() == 3, "effectful initializer or its argument removed");
  require(std::get<Stmt::Let>(body.stmts[0].node).var == 1, "live argument changed");
  require(std::get<Stmt::If>(body.stmts[1].node).then_body.stmts.empty(), "nested chain survived");
  require(std::get<Stmt::Let>(body.stmts[2].node).var == end + 1, "call lost or reordered");
  require(run_dead_code_elim(p).removed_bindings == 0, "DCE did not reach a fixed point");
}
} // namespace

int main() {
  check_call_targets();
  check_escape_dependencies();
  check_external_contracts();
  check_cascading_dead_bindings();
}
