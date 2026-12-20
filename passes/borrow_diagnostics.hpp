#pragma once

#include "frontend/diagnostic.hpp"
#include "passes/storage_aliases.hpp"

#include <cstdint>
#include <string>

namespace nebula::passes::detail {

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

using AliasKey = BorrowPlace;

struct ActiveBorrow {
  BorrowTokenId token_id = 0;
  AliasKey key;
  nebula::frontend::Span first_span{};
  BorrowOriginKind origin_kind = BorrowOriginKind::SummaryUnknown;
  std::string callee;
};

struct ConflictMatch {
  const ActiveBorrow* active = nullptr;
  std::string overlap;
  bool via_alias = false;
  bool via_token = false;
  bool via_unknown_origin = false;
};

inline std::string origin_reason(BorrowOriginKind origin_kind) {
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

inline std::string diag_code_for(AccessKind kind) {
  if (kind == AccessKind::Read) return "NBL-T093";
  if (kind == AccessKind::Write) return "NBL-T094";
  return "NBL-T095";
}

inline frontend::Diagnostic conflict_diagnostic(AccessKind kind,
                                                 const ConflictMatch& conflict,
                                                 frontend::Span conflict_span) {
  frontend::Diagnostic d;
  d.severity = frontend::Severity::Error;
  d.code = diag_code_for(kind);
  d.span = conflict_span;
  d.category = "typecheck";
  d.risk = frontend::DiagnosticRisk::High;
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

  return d;
}

} // namespace nebula::passes::detail
