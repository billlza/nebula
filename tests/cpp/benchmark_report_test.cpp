#include "cli/benchmark_report.hpp"

#include <cstdlib>
#include <iostream>
#include <string>
#include <string_view>

namespace {
void require(bool ok, std::string_view message) {
  if (!ok) {
    std::cerr << "benchmark report: " << message << '\n';
    std::exit(EXIT_FAILURE);
  }
}
} // namespace

int main() {
  const std::string record =
    "NEBULA_BENCH warmup_iterations=0 measure_iterations=3 samples=3 "
    "p50_ms=0 p90_ms=0.05 p99_ms=1e-1 mean_ms=0.04 stddev_ms=0 throughput_ops_s=25000 "
    "clock=steady_clock platform=macos-arm64 perf_capability=unsupported "
    "perf_counters=unsupported perf_reason=not_implemented";
  nebula::cli::BenchmarkReport report;
  std::string detail;
  require(report.empty(), "new report already contains results");
  require(report.add("sample,\"a\".nb", "log\n" + record + "\r\ndone\n", detail), "valid input");
  require(detail.empty() && !report.empty(), "valid record reported an error");
  const auto original = report.csv();
  require(original.find("\"sample,\"\"a\"\".nb\",0,3,3,0,0.05,1e-1,0.04,0,25000,") !=
            std::string::npos,
          "CSV must escape the name and preserve the reported numeric tokens");
  const auto reject = [&](const std::string &text) {
    require(!report.add("invalid", text, detail), "accepted invalid record");
    require(!detail.empty(), "invalid input must have a diagnosis");
    require(report.csv() == original, "invalid input changed earlier rows");
  };
  reject("unrelated log " + record);
  reject(record + "\n" + record);
  reject(record + " samples=3");
  reject(record + " malformed");
  reject(record.substr(0, record.find("perf_reason")));
  const auto changed = [&](std::string_view before, std::string_view after) {
    std::string text = record;
    text.replace(text.find(before), before.size(), after);
    reject(text);
  };
  changed("samples=3", "samples=1");
  changed("samples=3", "samples=3.5");
  changed("p50_ms=0", "p50_ms=2");
  changed("p99_ms=1e-1", "p99_ms=nan");
  changed("mean_ms=0.04", "mean_ms=0.04ms");
  changed("mean_ms=0.04", "mean_ms=0");
  changed("stddev_ms=0", "stddev_ms=-1");
  changed("stddev_ms=0", "stddev_ms=5e-324");
  changed("stddev_ms=0", "stddev_ms=1e-400");
  changed("mean_ms=0.04", "mean_ms=+-0.04");
  changed("mean_ms=0.04", "mean_ms=0,04");
  changed("mean_ms=0.04", "mean_ms=0x1p-3");
  changed("throughput_ops_s=25000", "throughput_ops_s=inf");
  require(report.add("second.nb", record, detail) && detail.empty(), "valid second row");
  require(report.csv().starts_with(original), "appending a row changed the original CSV");
}
