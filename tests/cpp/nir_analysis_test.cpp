#include "frontend/external_contract.hpp"
#include "nir/cfg.hpp"
#include "passes/call_target_resolver.hpp"
#include "passes/dead_code_elim.hpp"
#include "passes/escape_analysis.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>
#include <memory>
#include <string>
#include <string_view>
#include <vector>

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

void check_linear_flow_and_counts() {
  Program p;
  p.items.emplace_back().node = StructDef{};
  function(p, "target");
  auto &external = function(p, "external");
  external.is_extern = true;
  external.body.reset();
  auto &fn = function(p, "linear");
  fn.annotations = {"owner"};
  fn.params.push_back(Param{{}, 1, false, "live", Ty::Int()});
  fn.params.push_back(Param{{}, 2, false, "unused", Ty::Int()});
  fn.ret = Ty::Int();

  Block nested;
  append(nested, Stmt::Let{3, "callback", Ty::Callable({}, Ty::Void()),
                           expr(Expr::VarRef{0, "target", std::nullopt})});
  const auto *reachable = add_call(nested, 3);
  nested.stmts.back().annotations = {"site"};
  Block region;
  append(region, Stmt::Unsafe{std::move(nested)});
  region.stmts.back().annotations = {"inner"};
  append(*fn.body, Stmt::Region{"workspace", std::move(region)});
  fn.body->stmts.back().annotations = {"outer"};
  append(*fn.body, Stmt::Return{var(1)});
  const auto *unreachable = add_call(*fn.body, 3);
  append(*fn.body, Stmt::Return{var(2)});

  const auto graph = build_cfg(fn);
  require(graph.nodes.size() == 7, "entry, exit and all statements count, including dead tails");
  require(graph.nodes[3].region_stack == std::vector<std::string>{"workspace"} &&
            graph.nodes[3].annotation_stack ==
              std::vector<std::string>{"owner", "outer", "inner", "site"},
          "nested context changed during graph construction");
  require(graph.nodes[4].region_stack.empty() &&
            graph.nodes[4].annotation_stack == std::vector<std::string>{"owner"} &&
            graph.nodes[4].succ == std::vector<NodeId>{graph.exit},
          "context leaked or return fell through to an unreachable call");

  const auto targets = run_call_target_resolver(p);
  require(targets.function_count == 3 && targets.cfg_node_count == 11,
          "graph statistics must include empty and external functions but exclude data types");
  const auto &sites = targets.by_function.at("linear").by_call;
  require(sites.size() == 1 && sites.at(reachable).callee == "target" &&
            !sites.contains(unreachable),
          "straight-line resolution did not stop at the first return");
  for (auto profile : {EscapeAnalysisProfile::Fast, EscapeAnalysisProfile::Deep}) {
    const auto escapes = run_escape_analysis(p, targets, {profile});
    const auto &summary = escapes.by_function.at("linear");
    require(summary.return_depends_on_param == std::vector<bool>{true, false} &&
              summary.param_may_escape == std::vector<bool>{true, false},
            "unreachable return affected the parameter summary");
  }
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

void check_nested_call_targets() {
  Program p;
  auto &relay = function(p, "relay");
  relay.is_async = true;
  relay.params.push_back(Param{{}, 1, false, "p", Ty::Int()});
  append(*relay.body, Stmt::Return{var(1)});
  auto &fn = function(p, "caller");
  fn.is_async = true;
  fn.params.push_back(Param{{}, 1, false, "p", Ty::Int()});
  fn.params.push_back(Param{{}, 2, false, "unused", Ty::Int()});
  append(*fn.body, Stmt::Let{3, "f", Ty::Callable({Ty::Int()}, Ty::Int()),
                             expr(Expr::VarRef{0, "relay", std::nullopt})});
  Expr::Call call;
  call.kind = CallKind::Indirect;
  call.callee_var = 3;
  call.args.push_back(var(1));
  auto invoked = expr(std::move(call));
  const auto *site = &std::get<Expr::Call>(invoked->node);
  append(*fn.body, Stmt::Return{expr(Expr::Await{std::move(invoked)})});

  const auto targets = run_call_target_resolver(p);
  require(targets.by_function.at("caller").resolve(site).callee == "relay",
          "await lost its indirect target");
  for (auto profile : {EscapeAnalysisProfile::Fast, EscapeAnalysisProfile::Deep}) {
    const auto result = run_escape_analysis(p, targets, {profile});
    const auto &summary = result.by_function.at("caller");
    const std::vector<bool> expected{true, false};
    require(summary.param_may_escape == expected && summary.return_depends_on_param == expected,
            "await lost the returned argument or marked an unused one");
    require(summary.param_escape_unknown == std::vector<bool>(2, false),
            "a known awaited callee became unknown");
  }
}

void check_match_dependencies() {
  Program p;
  auto &recursive = function(p, "recursive");
  recursive.params.push_back(Param{{}, 1, false, "p", Ty::Int()});
  Expr::Match choice;
  choice.subject = expr(Expr::BoolLit{true});
  auto branch = std::make_unique<MatchExprArm>();
  Expr::Call self;
  self.callee = "recursive";
  self.args.push_back(var(1));
  branch->value = expr(std::move(self));
  choice.arms.push_back(std::move(branch));
  append(*recursive.body, Stmt::Return{expr(std::move(choice))});

  auto &fn = function(p, "unpack");
  fn.params.push_back(Param{{}, 1, false, "packet", Ty::Int()});
  fn.params.push_back(Param{{}, 2, false, "unrelated", Ty::Int()});
  Expr::Match unpack;
  unpack.subject = var(1);
  auto arm = std::make_unique<MatchExprArm>();
  arm->steps.push_back({Expr::Match::Arm::Kind::EnumVariant, 0, "Item", 0, Ty::Int(), {}});
  arm->bindings.push_back({1, {3, "item", Ty::Int(), {}}});
  Expr::Call unknown;
  unknown.callee = "unresolved";
  unknown.args.push_back(var(3));
  arm->value = expr(std::move(unknown));
  unpack.arms.push_back(std::move(arm));
  append(*fn.body, Stmt::ExprStmt{expr(std::move(unpack))});
  append(*fn.body, Stmt::Return{expr(Expr::IntLit{1})});

  auto &guarded = function(p, "guarded");
  guarded.params.push_back(Param{{}, 1, false, "subject", Ty::Int()});
  guarded.params.push_back(Param{{}, 2, false, "value", Ty::Int()});
  Expr::Match test;
  test.subject = var(1);
  auto candidate = std::make_unique<MatchExprArm>();
  candidate->steps.push_back({Expr::Match::Arm::Kind::EnumVariant, 0, "Item", 0, Ty::Int(), {}});
  candidate->bindings.push_back({1, {3, "item", Ty::Int(), {}}});
  Expr::Call predicate;
  predicate.callee = "unresolved";
  predicate.args.push_back(var(3));
  candidate->guard = expr(std::move(predicate));
  candidate->value = var(2);
  test.arms.push_back(std::move(candidate));
  append(*guarded.body, Stmt::Return{expr(std::move(test))});

  const auto targets = run_call_target_resolver(p);
  const auto result = run_escape_analysis(p, targets, {EscapeAnalysisProfile::Fast});
  require(result.by_function.at("recursive").param_escape_unknown == std::vector<bool>{true},
          "a match arm must contribute recursive call edges");
  const auto &summary = result.by_function.at("unpack");
  require(summary.param_escape_unknown == std::vector<bool>{true, false},
          "an unknown call in an arm must retain its payload origin");
  require(summary.return_depends_on_param == std::vector<bool>(2, false),
          "an unrelated return depends on the discarded match");
  const auto &guard = result.by_function.at("guarded");
  require(guard.param_escape_unknown == std::vector<bool>{true, false} &&
              guard.return_depends_on_param == std::vector<bool>{false, true},
          "a predicate may retain its argument without returning it");
}

void check_back_edge_uses() {
  Program p;
  auto &fn = function(p, "carry");
  for (VarId id = 1; id <= 4; ++id)
    fn.params.push_back(Param{{}, id, false, "p", Ty::Int()});
  auto &body = *fn.body;
  append(body, Stmt::Let{5, "current", Ty::Int(), var(1)});
  append(body, Stmt::Let{6, "result", Ty::Int(), var(2)});
  Block loop;
  append(loop, Stmt::AssignVar{6, "result", Ty::Int(), var(5)});
  Block stop;
  append(stop, Stmt::Break{});
  append(loop, Stmt::If{expr(Expr::BoolLit{false}), std::move(stop), std::nullopt});
  // The next use of current is earlier in the node array, via continue.
  append(loop, Stmt::AssignVar{5, "current", Ty::Int(), var(3)});
  append(loop, Stmt::Continue{});
  append(body, Stmt::While{expr(Expr::BoolLit{true}), std::move(loop)});
  append(body, Stmt::Return{var(6)});
  const auto summary = run_escape_analysis(p).by_function.at("carry");
  require(summary.return_depends_on_param == std::vector<bool>{true, true, true, false},
          "loop back edge lost a value read in the next iteration");
}

void check_wide_dependency_sets() {
  Program p;
  auto &fn = function(p, "wide");
  constexpr VarId local = std::numeric_limits<VarId>::max();
  constexpr VarId count = 131;
  for (VarId id = 1; id <= count; ++id)
    fn.params.push_back(Param{{}, id, false, "p", Ty::Int()});
  auto &body = *fn.body;
  append(body, Stmt::Let{local, "state", Ty::Int(), var(64)});
  std::vector<bool> returned(count, false);
  returned[63] = true;
  for (VarId id : {65u, 128u, 129u}) {
    Block branch;
    append(branch, Stmt::AssignVar{local, "state", Ty::Int(), var(id)});
    append(body, Stmt::If{expr(Expr::BoolLit{true}), std::move(branch), std::nullopt});
    returned[id - 1] = true;
  }
  Expr::Call unknown;
  unknown.callee = "unknown";
  unknown.args.push_back(var(count));
  append(body, Stmt::ExprStmt{expr(std::move(unknown))});
  append(body, Stmt::Return{var(local)});

  const auto summary = run_escape_analysis(p).by_function.at("wide");
  require(summary.return_depends_on_param == returned, "return dependency across word boundaries");
  std::vector<bool> uncertain(count, false);
  uncertain.back() = true;
  returned.back() = true;
  require(summary.param_escape_unknown == uncertain && summary.param_may_escape == returned,
          "escaped arguments must include partial final word");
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
  check_linear_flow_and_counts();
  check_call_targets();
  check_escape_dependencies();
  check_nested_call_targets();
  check_match_dependencies();
  check_back_edge_uses();
  check_wide_dependency_sets();
  check_external_contracts();
  check_cascading_dead_bindings();
}
