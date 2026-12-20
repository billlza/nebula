#pragma once

#include "frontend/typed_builders.hpp"

#include <cstddef>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {

// Use an ordinary match for a nested test. Its control flow checks the outer
// tag before reading a payload, in both diagnostic IR and generated code.
inline TExprPtr nested_match_condition(const MatchTest& test, TExprPtr subject) {
  TExpr::Match predicate;
  predicate.subject = std::move(subject);
  predicate.exhaustive = true;
  auto success = std::make_unique<TMatchExprArm>();
  MatchTest& success_test = *success;
  success_test = test;
  success->value = make_bool_lit_expr(true, test.span);
  predicate.arms.push_back(std::move(success));
  auto failure = std::make_unique<TMatchExprArm>();
  failure->span = test.span;
  failure->value = make_bool_lit_expr(false, test.span);
  predicate.arms.push_back(std::move(failure));
  auto result = std::make_unique<TExpr>();
  result->span = test.span;
  result->ty = Ty::Bool();
  result->node = std::move(predicate);
  return result;
}

// The type checker resolves every path segment before this projection.
// Keep the owner binding and the complete path together for borrow checks.
inline TExprPtr pattern_input_expr(const MatchTest& pattern,
                                   const std::vector<const TExpr::Match::Binding*>& targets,
                                   std::size_t source, const Ty& ty, Span span) {
  std::vector<std::string_view> fields;
  while (source != 0 && pattern.steps.at(source - 1).kind == MatchTest::Kind::Field) {
    const auto& step = pattern.steps[source - 1];
    fields.push_back(step.name);
    source = step.source;
  }
  const auto& owner = *targets.at(source);
  if (fields.empty()) return make_var_ref_expr(owner.name, ty, span, owner.binding_id);
  std::string path;
  for (auto it = fields.rbegin(); it != fields.rend(); ++it) {
    if (!path.empty()) path.push_back('.');
    path += *it;
  }
  auto out = std::make_unique<TExpr>();
  out->span = span;
  out->ty = ty;
  out->node = TExpr::FieldRef{owner.name, std::move(path), owner.binding_id};
  return out;
}

struct MatchArmBody {
  TBlock selected;
  std::vector<TStmt> guard_prefix;
};

// Each successful arm initializes this fresh slot exactly once. Rejection
// transfers to the next decision and an early '?' exits before the write.
inline void initialize_match_result(TExpr::Match& match, std::vector<MatchArmBody>& bodies,
                                    const TExpr::Match::Binding& slot) {
  for (std::size_t i = 0; i < match.arms.size(); ++i) {
    auto& arm = *match.arms[i];
    auto& init = bodies[i].selected.stmts.emplace_back();
    init.span = arm.span;
    init.node = TStmt::AssignVar{slot.name, slot.ty, std::move(arm.value), slot.binding_id, true};
  }
}

// A discarded Void match needs statements for its effects, with no result slot.
inline std::vector<MatchArmBody> discard_match_result(TExpr::Match& match) {
  std::vector<MatchArmBody> bodies;
  bodies.reserve(match.arms.size());
  for (auto& arm : match.arms) {
    auto& block = bodies.emplace_back().selected;
    block.span = arm->span;
    auto& effect = block.stmts.emplace_back();
    effect.span = arm->value->span;
    effect.node = TStmt::ExprStmt{std::move(arm->value)};
  }
  return bodies;
}

// The checker supplies subject tests, payload projections and fresh locals.
// The next decision has one insertion site, shared by pattern and guard
// failures. We only append inside that block, never to its ancestors.
inline void build_match_decisions(std::vector<TStmt>& out, TExpr::Match& match,
                                  std::vector<MatchArmBody> bodies,
                                  const std::vector<std::string>& annotations,
                                  const auto& test, const auto& bind, const auto& save_guard) {
  TBlock* continuation = nullptr;
  for (std::size_t i = 0; i < match.arms.size(); ++i) {
    auto& arm = *match.arms[i];
    auto& [body, guard_prefix] = bodies[i];
    auto& stmts = continuation ? continuation->stmts : out;
    const bool last = i + 1 == match.arms.size();
    const bool wildcard = arm.bindings.empty() && !arm.has_tests();
    const bool unconditional = !arm.guard && (wildcard || (match.exhaustive && last));
    if (unconditional && continuation && stmts.empty()) {
      *continuation = bind(arm, std::move(body));
      return;
    }

    if (continuation) continuation->shares_borrow_scope = true;
    if (arm.guard && !wildcard) {
      // Evaluate both the guard and the body with the same private bindings.
      // A returning body needs no flag. The next statement is its fallback.
      TExprPtr rejected;
      if (!last) rejected = save_guard(stmts, arm, bodies[i]);
      TBlock candidate{arm.span, std::move(guard_prefix), true};
      candidate.stmts.push_back(make_if_stmt(std::move(arm.guard), std::move(body),
                                             std::nullopt, arm.span));
      auto decision = make_if_stmt(test(arm), bind(arm, std::move(candidate)),
                                   std::nullopt, arm.span);
      if (i == 0) decision.annotations = annotations;
      stmts.push_back(std::move(decision));
      if (rejected) {
        stmts.push_back(make_if_stmt(std::move(rejected), TBlock{arm.span, {}},
                                     std::nullopt, arm.span));
        continuation = &std::get<TStmt::If>(stmts.back().node).then_body;
      }
      continue;
    }

    // Wildcards bind nothing, so their guard is the entire condition.
    append_stmt_vector(stmts, std::move(guard_prefix));
    auto condition = std::move(arm.guard);
    if (!condition) condition = unconditional ? make_bool_lit_expr(true, arm.span) : test(arm);
    TStmt decision;
    decision.span = arm.span;
    decision.node = TStmt::If{std::move(condition), bind(arm, std::move(body)),
                              std::nullopt, unconditional};
    if (i == 0) decision.annotations = annotations;
    stmts.push_back(std::move(decision));
    if (unconditional || last) return;
    continuation = &std::get<TStmt::If>(stmts.back().node).else_body.emplace();
    continuation->span = arm.span;
  }
}

} // namespace nebula::frontend
