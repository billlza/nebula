#pragma once

#include <cstddef>
#include <functional>
#include <memory>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::frontend {

struct QualifiedName {
  std::string package_name;
  std::string module_name;
  std::string local_name;

  bool empty() const { return local_name.empty(); }

  std::string display_name() const {
    if (package_name.empty() && module_name.empty()) return local_name;
    const auto prefix_size = [](const std::string& part) {
      return part.empty() ? 0 : part.size() + 2;
    };
    std::string result;
    result.reserve(prefix_size(package_name) + prefix_size(module_name) + local_name.size());
    if (!package_name.empty()) result.append(package_name).append("::");
    if (!module_name.empty()) result.append(module_name).append("::");
    result.append(local_name);
    return result;
  }
};

inline bool operator==(const QualifiedName& lhs, const QualifiedName& rhs) {
  return lhs.package_name == rhs.package_name && lhs.module_name == rhs.module_name &&
         lhs.local_name == rhs.local_name;
}

struct QualifiedNameHash {
  std::size_t operator()(const QualifiedName& name) const noexcept {
    const auto mix = [](std::size_t seed, const std::string& part) {
      const std::size_t value = std::hash<std::string>{}(part);
      return seed ^ (value + 0x9e3779b9 + (seed << 6) + (seed >> 2));
    };

    std::size_t seed = 0;
    seed = mix(seed, name.package_name);
    seed = mix(seed, name.module_name);
    seed = mix(seed, name.local_name);
    return seed;
  }
};

struct SourcePos {
  std::size_t offset = 0;
  int line = 1;
  int col = 1;
};

// Spans outlive the lexer and can leave their compilation unit in diagnostics.
// Share one immutable spelling per input, without a process-wide path table.
class SourcePath {
public:
  SourcePath() = default;
  explicit SourcePath(std::string path) {
    if (!path.empty()) path_ = std::make_shared<const std::string>(std::move(path));
  }

  bool empty() const noexcept { return !path_; }
  const std::string& str() const & noexcept {
    static const std::string empty_path;
    return path_ ? *path_ : empty_path;
  }
  const std::string& str() const && = delete;

  bool operator==(const SourcePath& other) const noexcept {
    return path_ == other.path_ || str() == other.str();
  }
  bool operator==(std::string_view other) const noexcept { return str() == other; }
  bool operator<(const SourcePath& other) const noexcept { return str() < other.str(); }

private:
  std::shared_ptr<const std::string> path_;
};

struct Span {
  SourcePos start{};
  SourcePos end{};
  SourcePath source_path;

  Span() = default;
  Span(SourcePos s, SourcePos e, std::string path = {})
      : start(s), end(e), source_path(std::move(path)) {}
  Span(SourcePos s, SourcePos e, const SourcePath& path)
      : start(s), end(e), source_path(path) {}

  void set_source_path(std::string path) { source_path = SourcePath(std::move(path)); }
};

struct SourceFile {
  std::string path;
  std::string text;
  std::string package_name;
  std::string module_name;
  std::vector<std::string> resolved_imports;

  std::string_view view() const { return std::string_view{text}; }
};

} // namespace nebula::frontend
