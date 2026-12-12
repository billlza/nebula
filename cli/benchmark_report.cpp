#include "cli/benchmark_report.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <cmath>
#include <cstdlib>
#include <string>
#include <string_view>

namespace nebula::cli {
namespace {

constexpr std::array<std::string_view, 14> columns = {
  "warmup_iterations", "measure_iterations", "samples", "p50_ms", "p90_ms", "p99_ms",
  "mean_ms", "stddev_ms", "throughput_ops_s", "clock", "platform", "perf_capability",
  "perf_counters", "perf_reason",
};

void append_cell(std::string &out, std::string_view cell) {
  if (cell.find_first_of(",\"\r\n") == std::string_view::npos) {
    out.append(cell);
    return;
  }
  out.push_back('"');
  for (const char ch : cell) {
    if (ch == '"')
      out.push_back('"');
    out.push_back(ch);
  }
  out.push_back('"');
}

std::string_view take_word(std::string_view &input) {
  constexpr std::string_view whitespace = " \t\r";
  const auto start = input.find_first_not_of(whitespace);
  if (start == std::string_view::npos) {
    input = {};
    return {};
  }
  const auto end = input.find_first_of(whitespace, start);
  const auto word = input.substr(start, end - start);
  input.remove_prefix(std::min(end, input.size()));
  return word;
}

using Fields = std::array<std::string_view, columns.size()>;

bool collect_fields(std::string_view output, Fields &fields, std::string &detail) {
  bool found = false;
  while (!output.empty()) {
    const auto newline = output.find('\n');
    auto line = output.substr(0, newline);
    output.remove_prefix(newline == std::string_view::npos ? output.size() : newline + 1);
    if (take_word(line) != "NEBULA_BENCH")
      continue;
    if (found) {
      detail = "multiple NEBULA_BENCH records for one executable";
      return false;
    }
    found = true;
    while (!line.empty()) {
      const auto token = take_word(line);
      if (token.empty())
        break;
      const auto equals = token.find('=');
      const auto column = std::find(columns.begin(), columns.end(), token.substr(0, equals));
      if (column == columns.end() || equals == std::string_view::npos || equals + 1 == token.size()) {
        detail = "unknown or incomplete benchmark field";
        return false;
      }
      auto &field = fields[static_cast<std::size_t>(column - columns.begin())];
      if (!field.empty()) {
        detail = "duplicate benchmark field: " + std::string(*column);
        return false;
      }
      field = token.substr(equals + 1);
    }
  }
  if (!found) {
    detail = "missing NEBULA_BENCH record";
    return false;
  }
  for (std::size_t i = 0; i < fields.size(); ++i) {
    if (fields[i].empty()) {
      detail = "missing benchmark field: " + std::string(columns[i]);
      return false;
    }
  }
  return true;
}

bool validate_fields(const Fields &fields, std::string &detail) {
  std::array<unsigned, 3> counts{};
  for (std::size_t i = 0; i < counts.size(); ++i) {
    const auto value = fields[i];
    const auto [end, error] = std::from_chars(value.data(), value.data() + value.size(), counts[i]);
    if (error != std::errc{} || end != value.data() + value.size()) {
      detail = "invalid benchmark count: " + std::string(columns[i]);
      return false;
    }
  }
  if (counts[1] == 0 || counts[1] != counts[2]) {
    detail = "sample count must equal the positive measurement count";
    return false;
  }

  std::array<double, 6> metrics{};
  for (std::size_t i = 0; i < metrics.size(); ++i) {
    const std::size_t column = counts.size() + i;
    const std::string token(fields[column]);
    char *end = nullptr;
    errno = 0;
    const double value = std::strtod(token.c_str(), &end);
    if (token.find_first_not_of("0123456789eE+-.") != std::string::npos ||
        end != token.data() + token.size() || errno == ERANGE || !std::isfinite(value) || value < 0) {
      detail = "invalid benchmark measurement: " + std::string(columns[column]);
      return false;
    }
    metrics[i] = value;
  }
  const auto &[p50, p90, p99, mean, deviation, throughput] = metrics;
  if (p50 > p90 || p90 > p99 || mean == 0 || throughput == 0) {
    detail = "inconsistent percentiles or non-positive benchmark mean or throughput";
    return false;
  }
  return true;
}

} // namespace

bool BenchmarkReport::add(std::string_view name, std::string_view output, std::string &detail) {
  detail.clear();
  Fields fields{};
  if (!collect_fields(output, fields, detail) || !validate_fields(fields, detail))
    return false;
  append_cell(rows_, name);
  for (const auto field : fields) {
    rows_.push_back(',');
    append_cell(rows_, field);
  }
  rows_.push_back('\n');
  return true;
}

std::string BenchmarkReport::csv() const {
  std::string result = "file";
  for (const auto column : columns) {
    result.push_back(',');
    result.append(column);
  }
  result.push_back('\n');
  result.append(rows_);
  return result;
}

} // namespace nebula::cli
