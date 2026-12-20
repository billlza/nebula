#pragma once

#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::frontend {

inline std::vector<std::string> split_field_path(std::string_view path) {
  std::vector<std::string> out;
  std::size_t start = 0;
  while (start < path.size()) {
    const std::size_t dot = path.find('.', start);
    const std::size_t end = (dot == std::string_view::npos) ? path.size() : dot;
    if (end > start) out.emplace_back(path.substr(start, end - start));
    if (dot == std::string_view::npos) break;
    start = dot + 1;
  }
  return out;
}

} // namespace nebula::frontend
