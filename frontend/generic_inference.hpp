#pragma once

#include "frontend/types.hpp"

#include <algorithm>
#include <cstddef>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::frontend::generics {

// Match type patterns without evaluating expressions or touching checker state.
// Constructors, enum payloads and function calls share these substitutions.
inline bool infer_type_args(const Ty& pattern,
                            const Ty& actual,
                            const std::unordered_set<std::string>& type_params,
                            std::unordered_map<std::string, Ty>& inferred) {
  if (pattern.kind == Ty::Kind::TypeParam && type_params.count(pattern.name) != 0) {
    auto it = inferred.find(pattern.name);
    if (it == inferred.end()) {
      inferred.insert({pattern.name, actual});
      return true;
    }
    return ty_equal(it->second, actual);
  }

  if (pattern.kind != actual.kind) return false;
  if (pattern.qualified_name.has_value() || actual.qualified_name.has_value()) {
    if (pattern.qualified_name.has_value() != actual.qualified_name.has_value()) return false;
    if (pattern.qualified_name.has_value() && *pattern.qualified_name != *actual.qualified_name) {
      return false;
    }
  } else if (pattern.name != actual.name) {
    return false;
  }

  if (pattern.kind == Ty::Kind::Callable) {
    if (pattern.callable_params.size() != actual.callable_params.size()) return false;
    if (pattern.callable_params_ref != actual.callable_params_ref) return false;
    for (std::size_t i = 0; i < pattern.callable_params.size(); ++i) {
      if (!infer_type_args(pattern.callable_params[i], actual.callable_params[i], type_params,
                           inferred)) {
        return false;
      }
    }
    if (pattern.callable_ret == nullptr || actual.callable_ret == nullptr) {
      return pattern.callable_ret == nullptr && actual.callable_ret == nullptr;
    }
    return infer_type_args(*pattern.callable_ret, *actual.callable_ret, type_params, inferred);
  }

  if (pattern.type_args.size() != actual.type_args.size()) return false;
  for (std::size_t i = 0; i < pattern.type_args.size(); ++i) {
    if (!infer_type_args(pattern.type_args[i], actual.type_args[i], type_params, inferred)) {
      return false;
    }
  }
  return true;
}

inline Ty substitute_type_params(const Ty& pattern,
                                 const std::unordered_map<std::string, Ty>& inferred) {
  if (pattern.kind == Ty::Kind::TypeParam) {
    auto it = inferred.find(pattern.name);
    if (it != inferred.end()) return it->second;
  }

  Ty out = pattern;
  if (pattern.kind == Ty::Kind::Callable) {
    out.callable_params.clear();
    out.callable_params.reserve(pattern.callable_params.size());
    for (const auto& param : pattern.callable_params) {
      out.callable_params.push_back(substitute_type_params(param, inferred));
    }
    if (pattern.callable_ret != nullptr) {
      out.callable_ret =
          std::make_shared<Ty>(substitute_type_params(*pattern.callable_ret, inferred));
    } else {
      out.callable_ret.reset();
    }
    return out;
  }

  out.type_args.clear();
  out.type_args.reserve(pattern.type_args.size());
  for (const auto& arg : pattern.type_args) {
    out.type_args.push_back(substitute_type_params(arg, inferred));
  }
  return out;
}

inline std::unordered_map<std::string, Ty> bind_type_params(
    const std::vector<std::string>& params, const std::vector<Ty>& args) {
  std::unordered_map<std::string, Ty> out;
  const std::size_t count = std::min(params.size(), args.size());
  for (std::size_t i = 0; i < count; ++i) out.insert({params[i], args[i]});
  return out;
}

inline bool all_type_params_inferred(const std::vector<std::string>& params,
                                     const std::unordered_map<std::string, Ty>& inferred) {
  for (const auto& param : params) {
    if (inferred.find(param) == inferred.end()) return false;
  }
  return true;
}

} // namespace nebula::frontend::generics
