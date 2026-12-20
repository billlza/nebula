#pragma once

#include "frontend/external_contract.hpp"
#include "passes/escape_analysis.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>

namespace nebula::passes::detail {

enum class EscapeState : std::uint8_t { KnownNoEscape = 0, KnownMayEscape = 1, Unknown = 2 };

inline EscapeState join_escape(EscapeState lhs, EscapeState rhs) {
  return static_cast<EscapeState>(
      std::max(static_cast<std::uint8_t>(lhs), static_cast<std::uint8_t>(rhs)));
}

struct InternalFuncSummary {
  std::vector<char> return_depends_on_param;
  std::vector<EscapeState> param_escape;
};

inline EscapeState summary_param_state(const InternalFuncSummary& s, std::size_t index) {
  if (index >= s.param_escape.size()) return EscapeState::Unknown;
  return s.param_escape[index];
}

inline InternalFuncSummary make_empty_summary(std::size_t nparams) {
  InternalFuncSummary out;
  out.return_depends_on_param.assign(nparams, 0);
  out.param_escape.assign(nparams, EscapeState::KnownNoEscape);
  return out;
}

inline InternalFuncSummary make_unknown_summary(std::size_t nparams) {
  InternalFuncSummary out;
  out.return_depends_on_param.assign(nparams, 1);
  out.param_escape.assign(nparams, EscapeState::Unknown);
  return out;
}

inline InternalFuncSummary make_extern_summary(const nir::Function& fn) {
  const std::size_t nparams = fn.params.size();
  const auto contract = nebula::frontend::parse_external_escape_contract(fn.annotations, nparams);
  if (!contract.has_annotations || !contract.errors.empty()) {
    return make_unknown_summary(nparams);
  }

  InternalFuncSummary out = make_unknown_summary(nparams);
  if (contract.has_return_contract) {
    out.return_depends_on_param.assign(nparams, 0);
    if (!contract.returns_fresh) {
      for (std::size_t i = 0; i < contract.return_depends_on_param.size(); ++i) {
        out.return_depends_on_param[i] = contract.return_depends_on_param[i] ? 1 : 0;
      }
    }
  }

  for (std::size_t i = 0; i < contract.param_states.size(); ++i) {
    switch (contract.param_states[i]) {
    case nebula::frontend::ExternalEscapeState::Unspecified:
      break;
    case nebula::frontend::ExternalEscapeState::NoEscape:
      out.param_escape[i] = EscapeState::KnownNoEscape;
      break;
    case nebula::frontend::ExternalEscapeState::MayEscape:
      out.param_escape[i] = EscapeState::KnownMayEscape;
      break;
    case nebula::frontend::ExternalEscapeState::Unknown:
      out.param_escape[i] = EscapeState::Unknown;
      break;
    }
  }
  return out;
}

inline bool has_valid_extern_contract(const nir::Function& fn) {
  if (!fn.is_extern) return false;
  const auto contract = nebula::frontend::parse_external_escape_contract(fn.annotations, fn.params.size());
  return contract.has_annotations && contract.errors.empty();
}

inline bool merge_summary(InternalFuncSummary& dst, const InternalFuncSummary& src) {
  bool changed = false;
  const std::size_t nret = std::min(dst.return_depends_on_param.size(), src.return_depends_on_param.size());
  for (std::size_t i = 0; i < nret; ++i) {
    if (dst.return_depends_on_param[i] || !src.return_depends_on_param[i]) continue;
    dst.return_depends_on_param[i] = 1;
    changed = true;
  }

  const std::size_t nparam = std::min(dst.param_escape.size(), src.param_escape.size());
  for (std::size_t i = 0; i < nparam; ++i) {
    const EscapeState joined = join_escape(dst.param_escape[i], src.param_escape[i]);
    if (joined == dst.param_escape[i]) continue;
    dst.param_escape[i] = joined;
    changed = true;
  }
  return changed;
}

inline FuncEscapeSummary export_summary(const InternalFuncSummary& in) {
  FuncEscapeSummary out;
  out.return_depends_on_param.assign(in.return_depends_on_param.size(), false);
  out.param_may_escape.assign(in.param_escape.size(), false);
  out.param_escape_unknown.assign(in.param_escape.size(), false);

  for (std::size_t i = 0; i < in.return_depends_on_param.size(); ++i) {
    out.return_depends_on_param[i] = in.return_depends_on_param[i] != 0;
  }

  for (std::size_t i = 0; i < in.param_escape.size(); ++i) {
    const EscapeState state = in.param_escape[i];
    const bool unknown = state == EscapeState::Unknown;
    const bool may_escape = state != EscapeState::KnownNoEscape;
    out.param_escape_unknown[i] = unknown;
    out.param_may_escape[i] = may_escape || unknown;
  }

  return out;
}

} // namespace nebula::passes::detail
