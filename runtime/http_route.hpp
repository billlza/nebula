#pragma once

#include <array>
#include <cstddef>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::rt {

struct HttpRouteParams2 {
  std::string first;
  std::string second;
};

struct HttpRouteParams3 {
  std::string first;
  std::string second;
  std::string third;
};

struct HttpRoutePatternSegment {
  bool parameter = false;
  std::string text;
};

struct HttpRoutePattern {
  std::string pattern;
  std::vector<HttpRoutePatternSegment> segments;
  std::size_t param_count = 0;
};

struct HttpRouteCaptureViews {
  std::array<std::string_view, 3> values{};
};

// The compiler and runtime must recognize exactly the same single-parameter
// patterns. The prefix and suffix borrow the pattern, including any NUL bytes.
struct HttpSingleParamPattern {
  bool recognized = false;
  bool valid = false;
  std::string_view prefix;
  std::string_view suffix;
};

inline HttpSingleParamPattern analyze_http_single_param_pattern(std::string_view pattern) {
  HttpSingleParamPattern out;
  const std::size_t colon = pattern.find("/:");
  if (colon == std::string_view::npos)
    return out;
  const std::size_t param_start = colon + 2;
  const std::size_t param_end = pattern.find('/', param_start);
  const std::size_t suffix_start =
    (param_end == std::string_view::npos) ? pattern.size() : param_end;
  if (pattern.find(':', suffix_start) != std::string_view::npos)
    return out;
  out.recognized = true;
  if (param_start >= pattern.size() || suffix_start == param_start)
    return out;
  out.valid = true;
  out.prefix = pattern.substr(0, colon + 1);
  out.suffix = pattern.substr(suffix_start);
  return out;
}

// A parameter consumes exactly one nonempty path segment. A successful
// view is only valid while the request path is alive and unchanged.
inline std::optional<std::string_view>
http_single_param_view(std::string_view prefix, std::string_view suffix, std::string_view path) {
  if (!path.starts_with(prefix))
    return std::nullopt;
  path.remove_prefix(prefix.size());
  if (path.size() <= suffix.size() || !path.ends_with(suffix))
    return std::nullopt;
  path.remove_suffix(suffix.size());
  if (path.find('/') != std::string_view::npos)
    return std::nullopt;
  return path;
}

inline bool http_path_matches_single_param(std::string_view prefix, std::string_view suffix,
                                           std::string_view path) {
  return http_single_param_view(prefix, suffix, path).has_value();
}

inline bool http_path_matches_trailing_prefix(std::string_view prefix, std::string_view path) {
  return http_path_matches_single_param(prefix, "", path);
}

} // namespace nebula::rt
