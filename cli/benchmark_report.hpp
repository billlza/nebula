#pragma once

#include <string>
#include <string_view>

namespace nebula::cli {

// Keep complete rows in memory until every requested benchmark has succeeded.
class BenchmarkReport {
public:
  [[nodiscard]] bool add(std::string_view name, std::string_view output, std::string &detail);
  [[nodiscard]] bool empty() const { return rows_.empty(); }
  [[nodiscard]] std::string csv() const;

private:
  std::string rows_;
};

} // namespace nebula::cli
