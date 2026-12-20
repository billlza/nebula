#pragma once

#include "frontend/borrow_path.hpp"
#include "frontend/diagnostic.hpp"
#include "frontend/typed_ast.hpp"

#include <algorithm>
#include <cstddef>
#include <optional>
#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {

// The type checker sees evaluation order within one source statement.
// Cross-statement lifetimes require escape summaries and resolved call targets.
// That analysis runs on NIR in passes/borrow_xstmt.cpp.
class StatementBorrows {
  struct Alias {
    LocalBindingId binding;
    BorrowPath path;

    [[nodiscard]] bool overlaps(const Alias& other) const {
      return binding != kInvalidLocalBindingId && binding == other.binding &&
             path.base == other.path.base && path.overlaps(other.path);
    }
  };

  struct Entry {
    Alias alias;
    Span span;
    bool shared;
  };

  enum class Access { Read, Write, RefBorrow };

public:
  explicit StatementBorrows(std::vector<Diagnostic>& diagnostics) : diags_(diagnostics) {}
  StatementBorrows(const StatementBorrows&) = delete;
  StatementBorrows& operator=(const StatementBorrows&) = delete;

  // A nested call has its own set of ref arguments, but shares the enclosing
  // statement's evaluation order. Same-call conflicts are reported once the
  // arguments are available, with both argument spans.
  using CallBorrows = std::vector<Alias>;

  // A guard runs inside the enclosing evaluation, so it must respect any
  // existing borrows. Its own temporary borrows end with the condition.
  // The NIR pass retains those which the callee may let escape.
  class GuardCondition {
    StatementBorrows& checker_;
    bool active_;
    std::size_t prior_;

  public:
    explicit GuardCondition(StatementBorrows& checker)
        : checker_(checker), active_(std::exchange(checker.active_, true)),
          prior_(checker.entries_.size()) {}
    GuardCondition(const GuardCondition&) = delete;
    GuardCondition& operator=(const GuardCondition&) = delete;
    ~GuardCondition() {
      checker_.entries_.resize(prior_);
      checker_.active_ = active_;
    }
  };

  // A function literal is evaluated now, but its body runs on invocation.
  // Keep its statement windows independent of those around the literal.
  class NestedBody {
    StatementBorrows& checker_;
    bool active_;
    std::vector<Entry> outer_;

  public:
    explicit NestedBody(StatementBorrows& checker)
        : checker_(checker), active_(std::exchange(checker.active_, false)) {
      outer_.swap(checker_.entries_);
    }
    NestedBody(const NestedBody&) = delete;
    NestedBody& operator=(const NestedBody&) = delete;
    ~NestedBody() {
      checker_.active_ = active_;
      outer_.swap(checker_.entries_);
    }
  };

  void begin_statement() {
    active_ = true;
    entries_.clear();
  }

  void end_statement() {
    active_ = false;
    entries_.clear();
  }

  void read(const TExpr& expr, Span span) {
    if (entries_.empty()) return;
    if (const auto alias = alias_of(expr)) check_access(*alias, span, Access::Read);
  }

  void write(LocalBindingId binding, BorrowPath path, Span span) {
    if (!entries_.empty()) check_access({binding, std::move(path)}, span, Access::Write);
  }

  void borrow(const TExpr& expr, Span span, CallBorrows& call, bool shared) {
    if (!active_) return;
    auto alias = alias_of(expr);
    if (!alias) return;
    for (const auto& entry : entries_) {
      if ((entry.shared && shared) || !entry.alias.overlaps(*alias)) continue;
      const bool same_call = std::any_of(call.begin(), call.end(), [&](const Alias& local) {
        return local.overlaps(*alias);
      });
      if (!same_call) {
        emit_statement_conflict(entry.alias.path.overlap_label(alias->path), entry.span, span,
                                Access::RefBorrow);
      }
      return;
    }
    call.push_back(*alias);
    entries_.push_back({std::move(*alias), span, shared});
  }

  void check_call(const std::string& callee, const std::vector<bool>& params_ref,
                  const std::vector<TExprPtr>& args, Span call_span,
                  const std::vector<bool>* shared = nullptr) {
    const std::size_t count = std::min(params_ref.size(), args.size());
    if (count < 2 || std::find(params_ref.begin(), params_ref.end(), true) == params_ref.end()) {
      return;
    }

    const auto exclusive = [&](std::size_t i) {
      return params_ref[i] && !(shared && i < shared->size() && (*shared)[i]);
    };
    std::vector<std::optional<Alias>> aliases;
    aliases.reserve(count);
    for (std::size_t i = 0; i < count; ++i) aliases.push_back(alias_of(*args[i]));
    for (std::size_t i = 0; i < count; ++i) {
      if (!aliases[i]) continue;
      for (std::size_t j = i + 1; j < count; ++j) {
        if (!exclusive(i) && !exclusive(j)) continue;
        if (!aliases[j] || !aliases[i]->overlaps(*aliases[j])) continue;
        const auto overlap = aliases[i]->path.overlap_label(aliases[j]->path);
        emit_call_conflict(params_ref[i] && params_ref[j], callee, overlap, call_span,
                           args[i]->span, args[j]->span);
      }
    }
  }

private:
  std::vector<Diagnostic>& diags_;
  bool active_ = false;
  std::vector<Entry> entries_;

  static std::optional<Alias> alias_of(const TExpr& expr) {
    if (const auto* var = std::get_if<TExpr::VarRef>(&expr.node)) {
      if (var->binding_id != kInvalidLocalBindingId)
        return Alias{var->binding_id, {var->name, std::nullopt}};
    } else if (const auto* field = std::get_if<TExpr::FieldRef>(&expr.node)) {
      if (field->base_binding_id != kInvalidLocalBindingId)
        return Alias{field->base_binding_id, {field->base, field->field}};
    }
    return std::nullopt;
  }

  void check_access(const Alias& alias, Span span, Access kind) {
    for (const auto& entry : entries_) {
      if (entry.shared && kind == Access::Read) continue;
      if (!entry.alias.overlaps(alias)) continue;
      emit_statement_conflict(entry.alias.path.overlap_label(alias.path), entry.span, span, kind);
      return;
    }
  }

  void emit_statement_conflict(const std::string& overlap, Span first_borrow_span,
                               Span conflict_span, Access access_kind) {
    Diagnostic d;
    d.severity = Severity::Error;
    d.code = "NBL-T092";
    d.span = conflict_span;
    d.category = "typecheck";
    d.risk = DiagnosticRisk::High;
    d.related_spans.push_back(first_borrow_span);
    d.related_spans.push_back(conflict_span);

    if (access_kind == Access::Read) {
      d.message = "same-statement borrow conflict on `" + overlap + "` during read access";
      d.cause = "value is read after being mutably borrowed by a ref parameter earlier in this statement";
      d.impact = "exclusive mutable borrow is violated and read/write ordering becomes unsafe";
      d.suggestions = {"move the read before the ref-taking call",
                       "or split this logic into multiple statements"};
    } else if (access_kind == Access::Write) {
      d.message = "same-statement borrow conflict on `" + overlap + "` during write access";
      d.cause = "value is written after being borrowed by a ref parameter earlier in this statement";
      d.impact = "exclusive mutable borrow is violated and may cause overlapping writes";
      d.suggestions = {"move the write before the ref-taking call",
                       "or split this logic into multiple statements"};
    } else {
      d.message = "same-statement borrow conflict on `" + overlap + "` during ref borrow";
      d.cause = "value is borrowed again as ref while an earlier ref borrow is still active in this statement";
      d.impact = "exclusive mutable borrow is violated by overlapping ref borrows";
      d.suggestions = {"avoid re-borrowing the same root in one statement",
                       "or split calls into separate statements"};
    }

    diags_.push_back(std::move(d));
  }

  void emit_call_conflict(bool both_ref, const std::string& callee, const std::string& overlap,
                          Span call_span, Span lhs_span, Span rhs_span) {
    Diagnostic d;
    d.severity = Severity::Error;
    d.code = both_ref ? "NBL-T090" : "NBL-T091";
    d.span = call_span;
    d.category = "typecheck";
    d.risk = DiagnosticRisk::High;
    d.related_spans.push_back(lhs_span);
    d.related_spans.push_back(rhs_span);
    if (both_ref) {
      d.message = "overlapping ref arguments in call to " + callee + " on `" + overlap + "`";
      d.cause = "a mutable ref overlaps another ref argument of this call";
      d.impact = "mutable access requires exclusive use of the borrowed storage";
      d.suggestions = {"pass distinct storage roots to each ref parameter",
                       "split the operation into separate calls to avoid overlapping mutable borrows"};
    } else {
      d.message = "ref parameter overlaps non-ref argument in call to " + callee + " on `" +
                  overlap + "`";
      d.cause = "a ref parameter and a non-ref argument overlap on the same mutable alias location";
      d.impact = "mutable borrow may overlap read/write access and break exclusivity guarantees";
      d.suggestions = {"avoid using the same base value in ref and non-ref arguments",
                       "compute non-ref values before taking the ref argument"};
    }
    diags_.push_back(std::move(d));
  }
};

} // namespace nebula::frontend
