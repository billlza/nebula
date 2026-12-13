#include "cli/cli_shared.hpp"
#include "cli/pipeline_disk_cache.hpp"
#include "private_fixture_directory.hpp"

#include <array>
#include <barrier>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <iterator>
#include <limits>
#include <stdexcept>
#include <thread>
#include <vector>

namespace {
namespace cache = nebula::cli::pipeline_cache;
using namespace nebula::frontend;

void require(bool condition, const std::string &reason) {
  if (!condition)
    throw std::runtime_error(reason);
}

std::string bytes(const fs::path &path) {
  std::ifstream in(path, std::ios::binary);
  in.exceptions(std::ios::badbit | std::ios::failbit);
  return {std::istreambuf_iterator<char>(in), {}};
}

CompilePipelineResult sample(std::size_t tag) {
  CompilePipelineResult result;
  result.analysis_elapsed_ms = 42;
  result.fn_count = 5;
  result.cfg_nodes = 9;
  result.dead_bindings_removed = tag;
  result.has_cached_cpp = true;
  result.cached_cpp = std::string(8193, static_cast<char>('a' + tag)) + "\n";
  result.has_warning = true;
  auto &diag = result.diags.emplace_back();
  diag.severity = Severity::Warning;
  diag.stage = DiagnosticStage::Build;
  diag.risk = DiagnosticRisk::Medium;
  diag.code = "diagnostic-" + std::to_string(tag);
  diag.message = std::string("first\0second", 12);
  diag.span = {{9, 3, 1}, {18, 4, 8}, "input.nb"};
  diag.suggestions = {"first suggestion", "second suggestion"};
  diag.related_spans.push_back({{0, 1, 1}, {2, 1, 3}, "module.nb"});
  diag.predictive = true;
  diag.confidence = 0.375;
  diag.machine_trigger_family_detail = "resolved";
  diag.machine_owner_reason = "inferred";
  diag.caused_by_code = "parent";
  return result;
}

void verify_sample(const CompilePipelineResult &result) {
  const auto tag = result.dead_bindings_removed;
  require(tag < 4, "invalid worker identity");
  const auto expected = sample(tag);
  require(result.analysis_elapsed_ms == expected.analysis_elapsed_ms &&
            result.fn_count == expected.fn_count && result.cfg_nodes == expected.cfg_nodes &&
            result.cached_cpp == expected.cached_cpp && result.has_cached_cpp &&
            result.has_warning && !result.has_error && !result.has_note && result.diags.size() == 1,
          "cache mixed or lost a result");
  const auto &diag = result.diags.front();
  require(diag.severity == Severity::Warning && diag.stage == DiagnosticStage::Build &&
            diag.risk == DiagnosticRisk::Medium && diag.code == expected.diags.front().code &&
            diag.message == expected.diags.front().message && diag.span.start.line == 3 &&
            diag.span.source_path == "input.nb" &&
            diag.span.end.offset == 18 && diag.suggestions == expected.diags.front().suggestions &&
            diag.related_spans.size() == 1 &&
            diag.related_spans.front().source_path == "module.nb" && diag.predictive &&
            diag.confidence == 0.375 && diag.machine_trigger_family_detail == "resolved" &&
            diag.machine_owner_reason == "inferred" && diag.caused_by_code == "parent",
          "diagnostic did not survive the round trip");
}

void check_record(const fs::path &root) {
  const auto path = root / "roundtrip.bin";
  const auto saved = sample(3);
  std::string detail;
  require(cache::write(path, "build", saved, detail), detail);
  CompilePipelineResult decoded;
  std::size_t retries = 0;
  require(cache::read(path, "build", decoded, detail, retries), detail);
  verify_sample(decoded);
  const auto original = bytes(path);
  require(cache::write(path, "build", decoded, detail) && bytes(path) == original,
          "round trip changed the encoded bytes");
  require(!cache::read(path, "preflight", decoded, detail, retries) && !detail.empty(),
          "wrong stage accepted");
  auto invalid = saved;
  invalid.diags.front().confidence = std::numeric_limits<double>::infinity();
  require(!cache::write(path, "build", invalid, detail) && !detail.empty() &&
            bytes(path) == original,
          "failed encoding replaced a valid cache record");
  invalid = saved;
  invalid.has_error = true;
  require(!cache::write(path, "build", invalid, detail) && bytes(path) == original,
          "inconsistent diagnostic flags accepted");

  const auto rejects = [&](const std::string &incomplete) {
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    out << incomplete;
    out.close();
    require(!cache::read(path, "build", decoded, detail, retries) && !detail.empty(),
            "damaged record accepted");
    require(retries == 0, "invalid records must not trigger an unstable-read retry");
    require(decoded.dead_bindings_removed == 3, "failed read changed its destination");
    verify_sample(decoded);
  };
  rejects({});
  rejects(original.substr(0, original.size() / 2));
  rejects(original.substr(0, original.size() - 1));
  rejects(original + "tail");
  auto changed = original;
  changed[changed.size() / 2] ^= 1;
  rejects(changed);

  CompilePipelineResult preflight;
  preflight.has_error = true;
  preflight.diags.emplace_back().code = "preflight-error";
  require(cache::write(path, "preflight", preflight, detail), detail);
  require(cache::read(path, "preflight", decoded, detail, retries), detail);
  require(decoded.has_error && !decoded.has_cached_cpp && decoded.cached_cpp.empty() &&
            decoded.diags.front().code == "preflight-error" && !decoded.diags.front().confidence,
          "preflight result lost its error or retained the previous payload");
}

void check_competing_writers(const fs::path &root) {
  const auto path = root / "competing.bin";
  std::array<std::string, 4> failures;
  std::barrier ready(static_cast<std::ptrdiff_t>(failures.size()));
  std::vector<std::thread> writers;
  for (std::size_t i = 0; i < failures.size(); ++i) {
    writers.emplace_back([&, i] {
      const auto result = sample(i);
      ready.arrive_and_wait();
      for (int iteration = 0; iteration < 4; ++iteration) {
        std::string detail;
        if (!cache::write(path, "same-key", result, detail)) {
          failures[i] = "competing write failed: " + detail;
          return;
        }
      }
    });
  }
  for (auto &thread : writers)
    thread.join();
  for (const auto &failure : failures)
    require(failure.empty(), failure);
  CompilePipelineResult result;
  std::size_t retries = 0;
  std::string detail;
  require(cache::read(path, "same-key", result, detail, retries), detail);
  verify_sample(result);
  for (const auto &entry : fs::directory_iterator(root)) {
    require(entry.path() == path || entry.path().filename() == "roundtrip.bin",
            "incomplete publication left a temporary file");
  }
}
} // namespace

int main() {
  try {
    const nebula::test::PrivateFixtureDirectory fixture("pipeline-cache");
    check_record(fixture.path());
    check_competing_writers(fixture.path());
    return EXIT_SUCCESS;
  } catch (const std::exception &error) {
    std::cerr << "pipeline cache: " << error.what() << '\n';
    return EXIT_FAILURE;
  }
}
