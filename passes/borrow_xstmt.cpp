#include "passes/borrow_xstmt.hpp"

#include "passes/local_loans.hpp"
#include "nir/visit.hpp"

#include <algorithm>
#include <cstdint>
#include <iterator>
#include <optional>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace nebula::passes {

namespace {

using nebula::frontend::Diagnostic;
using nebula::frontend::DiagnosticRisk;
using nebula::frontend::Severity;
using nebula::nir::Block;
using nebula::nir::Expr;
using nebula::nir::Function;
using nebula::nir::Stmt;
using nebula::nir::VarId;

using BorrowTokenId = std::uint32_t;

enum class BorrowOriginKind : std::uint8_t {
  KnownMayEscape,
  UnknownUnsafeBoundary,
  TargetUnknown,
  UnknownExternal,
  SummaryUnknown,
  UnknownOrigin
};

enum class AccessKind : std::uint8_t { Read, Write, RefBorrow };

using AliasKey = detail::BorrowPlace;

struct VarOrigin {
  std::unordered_set<BorrowTokenId> token_ids;
  bool has_unknown_origin = false;
};

struct ActiveBorrow {
  BorrowTokenId token_id = 0;
  AliasKey key;
  nebula::frontend::Span first_span{};
  BorrowOriginKind origin_kind = BorrowOriginKind::SummaryUnknown;
  std::string callee;
};

struct AccessRef {
  std::optional<AliasKey> alias;
  VarOrigin origin;
};

struct ConflictMatch {
  const ActiveBorrow* active = nullptr;
  std::string overlap;
  bool via_alias = false;
  bool via_token = false;
  bool via_unknown_origin = false;
};

struct DirectPersistDecision {
  bool persist = false;
  BorrowOriginKind origin_kind = BorrowOriginKind::KnownMayEscape;
};

static std::string origin_reason(BorrowOriginKind origin_kind) {
  switch (origin_kind) {
  case BorrowOriginKind::KnownMayEscape:
    return "callee summary marks this ref parameter as MayEscape";
  case BorrowOriginKind::UnknownUnsafeBoundary:
    return "callee is @unsafe and treated conservatively";
  case BorrowOriginKind::TargetUnknown:
    return "call target cannot be resolved for this indirect callable";
  case BorrowOriginKind::UnknownExternal:
    return "callee summary is unavailable (external or unresolved)";
  case BorrowOriginKind::SummaryUnknown:
    return "callee escape precision is unknown";
  case BorrowOriginKind::UnknownOrigin:
    return "value origin chain cannot be fully resolved";
  }
  return "unknown borrow origin";
}

class FunctionAnalyzer {
public:
  FunctionAnalyzer(const Function& fn,
                   const EscapeAnalysisResult& escape,
                   const std::unordered_map<std::string, const Function*>& functions,
                   const CallTargetResolution& resolution, const FuncRepOwner* storage)
      : fn_(fn), escape_(escape), functions_(functions), resolution_(resolution), aliases_(fn, storage) {}

  std::vector<Diagnostic> run() {
    if (!fn_.borrows.bounded.empty()) {
      const auto summary = ResolvedTargetState::known(nir::function_identity(fn_));
      for (auto index : fn_.borrows.bounded) {
        if (classify_ref(summary, index).persist) {
          detail::lifetime_error(diags_, "NBL-T170", "cannot prove bounded ref is not retained: " +
                                 fn_.params[index].name, fn_.params[index].span, fn_.span);
        }
      }
    }
    if (fn_.has_local_refs || fn_.borrows.returns_ref()) {
      detail::LocalLoans(fn_, functions_, aliases_, diags_).check([&](const Expr::Call& call, std::size_t i) {
        return classify_ref(resolve_call_target(call), i).persist;
      });
    }
    if (fn_.body.has_value()) analyze_block(*fn_.body, false);
    return std::move(diags_);
  }

private:
  const Function& fn_;
  const EscapeAnalysisResult& escape_;
  const std::unordered_map<std::string, const Function*>& functions_;
  const CallTargetResolution& resolution_;
  detail::StorageAliases aliases_;

  std::vector<Diagnostic> diags_;
  std::unordered_map<VarId, VarOrigin> var_origins_;
  std::vector<std::vector<ActiveBorrow>> active_frames_;
  BorrowTokenId next_token_id_ = 1;

  void merge_origin(VarOrigin& dst, const VarOrigin& src) const {
    dst.has_unknown_origin = dst.has_unknown_origin || src.has_unknown_origin;
    dst.token_ids.insert(src.token_ids.begin(), src.token_ids.end());
  }

  VarOrigin origin_for_assignment_rhs(const Expr& e) const {
    return std::visit(
        [&](auto&& n) -> VarOrigin {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Expr::VarRef>) {
            return origin_for_var(n.var);
          } else {
            VarOrigin out = origin_from_expr(e);
            out.token_ids.clear();
            return out;
          }
        },
        e.node);
  }

  VarOrigin origin_for_var(VarId var) const {
    if (var == 0) return {};
    auto it = var_origins_.find(var);
    if (it == var_origins_.end()) return {};
    return it->second;
  }

  VarOrigin origin_from_expr(const Expr& e) const {
    return std::visit(
        [&](auto&& n) -> VarOrigin {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Expr::IntLit> || std::is_same_v<N, Expr::BoolLit> ||
                        std::is_same_v<N, Expr::FloatLit> || std::is_same_v<N, Expr::StringLit>) {
            return {};
          } else if constexpr (std::is_same_v<N, Expr::VarRef>) {
            return origin_for_var(n.var);
          } else if constexpr (std::is_same_v<N, Expr::FieldRef>) {
            return origin_for_var(n.base_var);
          } else if constexpr (std::is_same_v<N, Expr::Call>) {
            VarOrigin out;
            const auto target = resolve_call_target(n);
            if (!target.is_known()) {
              out.has_unknown_origin = true;
              return out;
            }

            auto sit = escape_.by_function.find(target.callee);
            if (sit == escape_.by_function.end()) {
              out.has_unknown_origin = true;
              return out;
            }

            const auto& s = sit->second;
            for (std::size_t i = 0; i < n.args.size() && i < s.return_depends_on_param.size(); ++i) {
              if (!s.return_depends_on_param[i]) continue;
              const auto arg_origin = origin_from_expr(*n.args[i]);
              out.has_unknown_origin = out.has_unknown_origin || arg_origin.has_unknown_origin;
            }
            if (is_unsafe_function(target.callee)) {
              out.has_unknown_origin = true;
            }
            return out;
          } else {
            VarOrigin out;
            nir::for_each_expr_child(n, [&](const Expr& child) {
              merge_origin(out, origin_from_expr(child));
            });
            return out;
          }
        },
        e.node);
  }

  AccessRef access_from_expr(const Expr& e) const {
    AccessRef out;
    out.alias = aliases_.place(e);
    if (out.alias.has_value()) {
      if (!out.alias->path.field) {
        out.origin = origin_for_var(out.alias->base_var);
      } else {
        out.origin = {};
      }
      return out;
    }
    out.origin = origin_from_expr(e);
    return out;
  }

  void push_frame() { active_frames_.push_back({}); }

  void pop_frame(bool propagate_to_parent) {
    if (active_frames_.empty()) return;
    auto frame = std::move(active_frames_.back());
    active_frames_.pop_back();
    if (!propagate_to_parent || active_frames_.empty()) return;
    auto& parent = active_frames_.back();
    parent.reserve(parent.size() + frame.size());
    for (auto& b : frame) parent.push_back(std::move(b));
  }

  std::optional<ConflictMatch> find_conflict(const AccessRef& access,
                                             bool allow_unknown_origin) const {
    if (active_frames_.empty()) return std::nullopt;
    const bool has_alias = access.alias.has_value();
    const bool has_token = !access.origin.token_ids.empty();
    const bool has_unknown_origin = allow_unknown_origin && access.origin.has_unknown_origin;
    if (!has_alias && !has_token && !has_unknown_origin) return std::nullopt;

    for (auto fit = active_frames_.rbegin(); fit != active_frames_.rend(); ++fit) {
      for (auto bit = fit->rbegin(); bit != fit->rend(); ++bit) {
        const ActiveBorrow& active = *bit;
        if (has_alias && active.key.overlaps(*access.alias)) {
          return ConflictMatch{&active, active.key.path.overlap_label(access.alias->path),
                               true, false, false};
        }
        // For a known root the exact field path takes precedence over its
        // coarser origin token. Different roots can still share a borrow.
        if (has_alias && active.key.base_var == access.alias->base_var) continue;
        if (has_token && access.origin.token_ids.contains(active.token_id)) {
          return ConflictMatch{&active, active.key.path.describe(), false, true, false};
        }
        if (has_unknown_origin) {
          return ConflictMatch{&active, active.key.path.describe(), false, false, true};
        }
      }
    }
    return std::nullopt;
  }

  std::string diag_code_for(AccessKind kind) const {
    if (kind == AccessKind::Read) return "NBL-T093";
    if (kind == AccessKind::Write) return "NBL-T094";
    return "NBL-T095";
  }

  void emit_conflict_diag(AccessKind kind,
                          const ConflictMatch& conflict,
                          nebula::frontend::Span conflict_span) {
    Diagnostic d;
    d.severity = Severity::Error;
    d.code = diag_code_for(kind);
    d.span = conflict_span;
    d.category = "typecheck";
    d.risk = DiagnosticRisk::High;
    d.related_spans.push_back(conflict.active->first_span);
    d.related_spans.push_back(conflict_span);

    if (kind == AccessKind::Read) {
      d.message = "cross-statement borrow conflict on `" + conflict.overlap + "` during read access";
      d.impact = "exclusive mutable borrow is violated across statement boundaries";
      d.suggestions = {"move the read before the ref-taking call",
                       "or isolate the ref-taking operation in a separate block"};
    } else if (kind == AccessKind::Write) {
      d.message = "cross-statement borrow conflict on `" + conflict.overlap + "` during write access";
      d.impact = "exclusive mutable borrow is violated by overlapping writes";
      d.suggestions = {"perform this write before the ref-taking call",
                       "or end the borrow by splitting into separate blocks"};
    } else {
      d.message = "cross-statement borrow conflict on `" + conflict.overlap + "` during ref borrow";
      d.impact = "exclusive mutable borrow is violated by overlapping borrow windows";
      d.suggestions = {"end the earlier borrow before taking another ref borrow",
                       "or borrow disjoint storage roots"};
    }

    if (conflict.via_alias) {
      d.cause =
          "later-statement access overlaps an active ref borrow from an earlier statement on the same alias location";
    } else if (conflict.via_token) {
      d.cause = "later-statement access derives from the same borrow token created by an earlier ref borrow";
    } else {
      d.cause = "analysis cannot prove origin is disjoint from an active ref borrow (" +
                origin_reason(conflict.active->origin_kind) + ")";
    }

    diags_.push_back(std::move(d));
  }

  bool check_conflict(AccessKind kind, const AccessRef& access, nebula::frontend::Span span) {
    const bool allow_unknown_origin = kind == AccessKind::RefBorrow;
    auto conflict = find_conflict(access, allow_unknown_origin);
    if (!conflict.has_value()) return false;
    emit_conflict_diag(kind, *conflict, span);
    return true;
  }

  bool is_unsafe_function(const std::string& callee) const {
    auto it = functions_.find(callee);
    if (it == functions_.end()) return false;
    const auto& anns = it->second->annotations;
    return std::find(anns.begin(), anns.end(), "unsafe") != anns.end();
  }

  ResolvedTargetState resolve_call_target(const Expr::Call& call) const {
    if (call.kind == nebula::nir::CallKind::Direct) {
      return ResolvedTargetState::known(nebula::nir::call_target_identity(call));
    }
    return resolution_.resolve(nebula::nir::function_identity(fn_), &call);
  }

  DirectPersistDecision classify_ref(const ResolvedTargetState& target,
                                     std::size_t index) const {
    if (!target.is_known()) return {true, BorrowOriginKind::TargetUnknown};
    if (is_unsafe_function(target.callee)) return {true, BorrowOriginKind::UnknownUnsafeBoundary};

    const auto it = escape_.by_function.find(target.callee);
    if (it == escape_.by_function.end()) return {true, BorrowOriginKind::UnknownExternal};
    const auto& summary = it->second;
    if (index >= summary.param_may_escape.size() ||
        index >= summary.param_escape_unknown.size() || summary.param_escape_unknown[index]) {
      return {true, BorrowOriginKind::SummaryUnknown};
    }
    if (!summary.param_may_escape[index]) return {};

    return {true, BorrowOriginKind::KnownMayEscape};
  }

  void commit_pending(std::vector<ActiveBorrow>& pending) {
    if (pending.empty()) return;
    if (active_frames_.empty()) push_frame();
    auto& frame = active_frames_.back();
    frame.reserve(frame.size() + pending.size());
    for (auto& b : pending) {
      if (b.key.base_var != 0) var_origins_[b.key.base_var].token_ids.insert(b.token_id);
      frame.push_back(std::move(b));
    }
    pending.clear();
  }

  void analyze_call(const Expr::Call& call, std::vector<ActiveBorrow>& pending) {
    for (std::size_t i = 0; i < call.args.size(); ++i) {
      const bool wants_ref = (i < call.args_ref.size()) && call.args_ref[i];
      const Expr& arg = *call.args[i];
      if (wants_ref) {
        AccessRef access = access_from_expr(arg);
        (void)check_conflict(AccessKind::RefBorrow, access, arg.span);
      } else {
        analyze_expr(arg, pending);
      }
    }

    if (std::find(call.args_ref.begin(), call.args_ref.end(), true) == call.args_ref.end()) return;
    const auto resolved_target = resolve_call_target(call);
    const auto count = std::min(call.args_ref.size(), call.args.size());
    for (std::size_t i = 0; i < count; ++i) {
      if (!call.args_ref[i]) continue;
      const auto persist = classify_ref(resolved_target, i);
      if (!persist.persist) continue;
      auto alias = aliases_.place(*call.args[i]);
      if (!alias.has_value()) continue;

      ActiveBorrow borrow;
      borrow.token_id = next_token_id_++;
      borrow.key = *alias;
      borrow.first_span = call.args[i]->span;
      borrow.origin_kind = persist.origin_kind;
      borrow.callee = resolved_target.is_known() ? resolved_target.callee
                                                 : nebula::nir::call_target_identity(call);
      pending.push_back(std::move(borrow));
    }
  }

  void analyze_expr(const Expr& e, std::vector<ActiveBorrow>& pending) {
    std::visit(
        [&](auto&& n) {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Expr::VarRef> || std::is_same_v<N, Expr::FieldRef>) {
            AccessRef access = access_from_expr(e);
            (void)check_conflict(AccessKind::Read, access, e.span);
          } else if constexpr (std::is_same_v<N, Expr::Call>) {
            analyze_call(n, pending);
          } else {
            nir::for_each_expr_child(n, [&](const Expr& child) { analyze_expr(child, pending); });
          }
        },
        e.node);
  }

  void analyze_stmt(const Stmt& s) {
    aliases_.check_statement(s, [&](const auto& first, const auto& use) {
      detail::lifetime_error(diags_, "NBL-T171", "ref overlaps another handle to the same storage",
                             use, first);
    });
    std::vector<ActiveBorrow> pending;

    std::visit(
        [&](auto&& st) {
          using S = std::decay_t<decltype(st)>;
          if constexpr (std::is_same_v<S, Stmt::Declare>) {
            var_origins_.erase(st.var);
          } else if constexpr (std::is_same_v<S, Stmt::Let>) {
            analyze_expr(*st.value, pending);
            var_origins_[st.var] = origin_for_assignment_rhs(*st.value);
          } else if constexpr (std::is_same_v<S, Stmt::AssignVar>) {
            analyze_expr(*st.value, pending);
            AccessRef lhs;
            lhs.alias = aliases_.write(s, {st.var, {st.name, std::nullopt}});
            lhs.origin = origin_for_var(st.var);
            (void)check_conflict(AccessKind::Write, lhs, s.span);
            var_origins_[st.var] = origin_for_assignment_rhs(*st.value);
          } else if constexpr (std::is_same_v<S, Stmt::AssignField>) {
            analyze_expr(*st.value, pending);
            AccessRef lhs;
            lhs.alias = aliases_.write(s, {st.base_var, {st.base_name, st.field}});
            lhs.origin = origin_for_var(st.base_var);
            (void)check_conflict(AccessKind::Write, lhs, s.span);
          } else if constexpr (std::is_same_v<S, Stmt::ExprStmt>) {
            analyze_expr(*st.expr, pending);
          } else if constexpr (std::is_same_v<S, Stmt::Return>) {
            analyze_expr(*st.value, pending);
          } else if constexpr (std::is_same_v<S, Stmt::If>) {
            analyze_expr(*st.cond, pending);
            commit_pending(pending);
            analyze_block(st.then_body, false);
            if (st.else_body.has_value()) analyze_block(*st.else_body, false);
          } else if constexpr (std::is_same_v<S, Stmt::Region>) {
            analyze_block(st.body, false);
          } else if constexpr (std::is_same_v<S, Stmt::Unsafe>) {
            analyze_block(st.body, false);
          } else if constexpr (std::is_same_v<S, Stmt::For>) {
            analyze_expr(*st.start, pending);
            analyze_expr(*st.end, pending);
            commit_pending(pending);
            var_origins_.erase(st.var);
            analyze_block(st.body, true);
          } else if constexpr (std::is_same_v<S, Stmt::While>) {
            analyze_expr(*st.cond, pending);
            commit_pending(pending);
            analyze_block(st.body, true);
          } else if constexpr (std::is_same_v<S, Stmt::Break> ||
                               std::is_same_v<S, Stmt::Continue>) {
            // no-op
          }
        },
        s.node);

    commit_pending(pending);
  }

  void analyze_block(const Block& b, bool propagate_to_parent) {
    push_frame();
    for (const auto& s : b.stmts) analyze_stmt(s);
    pop_frame(propagate_to_parent);
  }
};

} // namespace

BorrowXStmtResult run_borrow_xstmt(const nebula::nir::Program& p,
                                   const EscapeAnalysisResult& escape,
                                   const CallTargetResolution& resolution,
                                   const RepOwnerResult& ownership) {
  std::unordered_map<std::string, const Function*> functions;
  for (const auto& item : p.items) {
    if (!std::holds_alternative<Function>(item.node)) continue;
    const auto& fn = std::get<Function>(item.node);
    functions.insert({nebula::nir::function_identity(fn), &fn});
  }

  BorrowXStmtResult out;
  for (const auto& item : p.items) {
    if (!std::holds_alternative<Function>(item.node)) continue;
    const auto& fn = std::get<Function>(item.node);
    FunctionAnalyzer analyzer(fn, escape, functions, resolution, ownership.find(nir::function_identity(fn)));
    auto diags = analyzer.run();
    out.diags.insert(out.diags.end(),
                     std::make_move_iterator(diags.begin()),
                     std::make_move_iterator(diags.end()));
  }
  return out;
}

BorrowXStmtResult run_borrow_xstmt(const nebula::nir::Program& p,
                                   const EscapeAnalysisResult& escape) {
  const auto resolution = run_call_target_resolver(p);
  const auto ownership = run_rep_owner_infer(p, escape, {}, &resolution);
  return run_borrow_xstmt(p, escape, resolution, ownership);
}

} // namespace nebula::passes
