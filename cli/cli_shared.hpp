#pragma once

#include <algorithm>
#include <cstdint>
#include <cstddef>
#include <filesystem>
#include <memory>
#include <optional>
#include <ostream>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "artifact_metadata.hpp"
#include "build_types.hpp"
#include "compiler_execution.hpp"
#include "freestanding_toolchain.hpp"
#include "hosted_native_dependencies.hpp"
#include "hosted_toolchain.hpp"
#include "frontend/diagnostic.hpp"
#include "frontend/runtime_profile.hpp"
#include "frontend/typed_ast.hpp"
#include "nir/lower.hpp"
#include "passes/async_explain.hpp"
#include "passes/rep_owner_infer.hpp"

namespace fs = std::filesystem;

// Only normalize separators in serialized paths. Keep native paths for I/O,
// and leave literal backslashes in POSIX filenames untouched.
inline std::string portable_cli_path(std::string path) {
#if defined(_WIN32)
  std::replace(path.begin(), path.end(), '\\', '/');
#endif
  return path;
}

enum class AnalysisProfile : std::uint8_t { Auto, Fast, Deep };
enum class AnalysisTier : std::uint8_t { Auto, Basic, Smart, Deep };
enum class DiagFormat : std::uint8_t { Text, Json };
enum class DiagView : std::uint8_t { Auto, Raw, Grouped };
enum class WarnPolicy : std::uint8_t { Strict, Balanced, Lenient };
enum class GateProfile : std::uint8_t { Strict, Balanced, Lenient };
enum class RootCauseV2Mode : std::uint8_t { Auto, On, Off };
enum class RunGate : std::uint8_t { High, All, None };
enum class PreflightMode : std::uint8_t { Fast, Off };
enum class CrossStageReuseMode : std::uint8_t { Off, Safe };
enum class DiskCacheMode : std::uint8_t { Off, On };
enum class CompileFlavor : std::uint8_t { Normal, Test, Bench };
enum class CacheReportFormat : std::uint8_t { Text, Json };
enum class BuildArtifactKind : std::uint8_t {
  Executable,
  StaticLib,
  SharedLib,
  FreestandingObject,
};

using nebula::frontend::effective_no_std;
using nebula::frontend::effective_strict_region;
using nebula::frontend::is_system_profile;
using nebula::frontend::panic_policy_requires_host_unwind;
using nebula::frontend::PanicPolicy;
using nebula::frontend::RuntimeProfile;

struct NativeSourceSpec {
  fs::path path;
  NativeSourceLanguage language = NativeSourceLanguage::Cxx;
  std::vector<fs::path> include_dirs;
  std::vector<std::string> defines;
  std::vector<std::string> arch;
  std::vector<std::string> cpu_features;
};

struct NativeGeneratedHeaderConfig {
  fs::path out;
  fs::path template_path;
  std::vector<std::pair<std::string, std::string>> values;
};

struct NativeBuildConfig {
  std::vector<fs::path> c_sources;
  std::vector<fs::path> cxx_sources;
  std::vector<fs::path> include_dirs;
  std::vector<std::string> defines;
  std::vector<NativeSourceSpec> sources;
  std::vector<NativeGeneratedHeaderConfig> generated_headers;

  [[nodiscard]] bool empty() const {
    return c_sources.empty() && cxx_sources.empty() && include_dirs.empty() && defines.empty() &&
           sources.empty() && generated_headers.empty();
  }
};

struct NativeSourceInput {
  fs::path path;
  NativeSourceLanguage language = NativeSourceLanguage::Cxx;
  std::vector<fs::path> include_dirs;
  std::vector<std::string> defines;
  std::vector<std::string> extra_flags;
  std::string package_name;
};

struct NativeBuildInputs {
  std::vector<NativeSourceInput> sources;

  [[nodiscard]] bool empty() const { return sources.empty(); }
};

inline constexpr std::uint32_t kWarnClassApi = 1u << 0;
inline constexpr std::uint32_t kWarnClassPerformance = 1u << 1;
inline constexpr std::uint32_t kWarnClassBestPractice = 1u << 2;
inline constexpr std::uint32_t kWarnClassSafety = 1u << 3;
inline constexpr std::uint32_t kWarnClassGeneral = 1u << 4;
inline constexpr std::uint32_t kWarnClassAll = kWarnClassApi | kWarnClassPerformance |
                                               kWarnClassBestPractice | kWarnClassSafety |
                                               kWarnClassGeneral;

inline constexpr std::uint32_t kGateDimApiLifecycle = 1u << 0;
inline constexpr std::uint32_t kGateDimPerfRuntime = 1u << 1;
inline constexpr std::uint32_t kGateDimBestPracticeDrift = 1u << 2;
inline constexpr std::uint32_t kGateDimSafetyContract = 1u << 3;
inline constexpr std::uint32_t kGateDimGeneral = 1u << 4;
inline constexpr std::uint32_t kGateDimAll = kGateDimApiLifecycle | kGateDimPerfRuntime |
                                             kGateDimBestPracticeDrift | kGateDimSafetyContract |
                                             kGateDimGeneral;

struct CliOptions {
  bool warnings_as_errors = false;
  bool strict_region = false;
  bool dump_ownership = false;
  bool dump_cfg_ir = false;
  bool emit_cpp = false;
  bool reuse = false;
  bool no_build = false;
  int run_timeout_ms = 0;
  bool run_cache = false;
  bool profile_explicit = false;
  bool analysis_tier_explicit = false;
  bool warn_policy_explicit = false;
  bool cache_report = false;
  bool disk_cache_prune = false;
  bool no_std = false;
  bool runtime_profile_explicit = false;
  bool hosted_runtime_profile_requested = false;
  bool target_explicit = false;
  bool panic_policy_explicit = false;

  BuildMode mode = BuildMode::Debug;
  AnalysisProfile analysis_profile = AnalysisProfile::Auto;
  AnalysisTier analysis_tier = AnalysisTier::Auto;
  DiagFormat diag_format = DiagFormat::Text;
  DiagView diag_view = DiagView::Auto;
  WarnPolicy warn_policy = WarnPolicy::Balanced;
  GateProfile gate_profile = GateProfile::Balanced;
  RootCauseV2Mode root_cause_v2 = RootCauseV2Mode::Auto;
  RunGate run_gate = RunGate::High;
  PreflightMode preflight = PreflightMode::Fast;
  CrossStageReuseMode cross_stage_reuse = CrossStageReuseMode::Off;
  DiskCacheMode disk_cache = DiskCacheMode::Off;
  CacheReportFormat cache_report_format = CacheReportFormat::Text;
  RuntimeProfile runtime_profile = RuntimeProfile::Hosted;
  PanicPolicy panic_policy = PanicPolicy::Abort;
  int diag_budget_ms = 0;
  int diag_grouping_delay_ms = 0;
  int max_root_causes = 0;
  int root_cause_top_k = 8;
  int root_cause_min_covered = 0;
  int disk_cache_ttl_sec = 3600;
  int disk_cache_max_entries = 256;
  std::uint32_t warn_class_force_on_mask = 0;
  std::uint32_t warn_class_force_off_mask = 0;
  std::uint32_t gate_dimension_force_on_mask = 0;
  std::uint32_t gate_dimension_force_off_mask = 0;

  fs::path disk_cache_dir = ".nebula-cache";
  fs::path out_dir = "generated_cpp";
  fs::path dir = "examples";
  std::optional<std::string> bench_name;
  fs::path repo_root = ".";
  fs::path self_executable;
  fs::path include_root;
  fs::path std_root;
  fs::path backend_sdk_root;
  std::optional<fs::path> freestanding_toolchain_root;
  std::string include_root_error;
  std::string std_root_error;
  std::string backend_sdk_root_error;
  std::string target = "host";
  std::optional<fs::path> out_path;
  std::vector<std::string> run_args;
  bool root_cause_v2_default_on = false;
  BuildArtifactKind artifact_kind = BuildArtifactKind::Executable;
};

struct CompilePipelineOptions {
  BuildMode mode = BuildMode::Debug;
  AnalysisProfile profile = AnalysisProfile::Fast;
  AnalysisTier analysis_tier = AnalysisTier::Basic;
  bool strict_region = false;
  bool warnings_as_errors = false;
  bool include_lint = true;
  bool allow_cross_stage_reuse = false;
  // The compiler identity is mandatory for both persistent stages. In-memory
  // analysis within one process does not need to hash its own executable.
  std::optional<std::string> disk_cache_compiler_sha256;
  bool disk_cache_prune = false;
  bool dump_ownership = false;
  bool dump_cfg_ir = false;
  bool no_std = false;
  RuntimeProfile runtime_profile = RuntimeProfile::Hosted;
  PanicPolicy panic_policy = PanicPolicy::Abort;
  int budget_ms = 0;
  int disk_cache_ttl_sec = 3600;
  int disk_cache_max_entries = 256;
  fs::path disk_cache_dir = ".nebula-cache";
  std::string source_path;
  std::string cache_key_source;
  std::string target = "host";
  nebula::frontend::DiagnosticStage stage = nebula::frontend::DiagnosticStage::Build;

  bool freestanding_x86_64 = false;

  void select_target(const CliOptions &opt, bool allow_freestanding) {
    no_std = effective_no_std(opt.runtime_profile, opt.no_std);
    runtime_profile = opt.runtime_profile;
    panic_policy = opt.panic_policy;
    target = opt.target;
    freestanding_x86_64 = allow_freestanding && runtime_profile == RuntimeProfile::System &&
                          target == nebula::cli::kFreestandingTargetTriple &&
                          panic_policy == PanicPolicy::Trap;
  }

  void enable_disk_cache(const CliOptions &opt, const std::string &compiler_sha256) {
    disk_cache_compiler_sha256 = compiler_sha256;
    disk_cache_ttl_sec = opt.disk_cache_ttl_sec;
    disk_cache_max_entries = opt.disk_cache_max_entries;
    disk_cache_dir = opt.disk_cache_dir;
    disk_cache_prune = opt.disk_cache_prune;
  }
};

struct BuildInputFileIdentity {
  fs::path path;
  std::uintmax_t size = 0U;
  std::string sha256;
};

struct BuildInputDirectoryIdentity {
  fs::path path;
  std::uint64_t entry_count = 0U;
  std::string membership_sha256;
};

struct LoadedProjectInput {
  fs::path project_root;
  fs::path root_manifest_path;
  fs::path lockfile_path;
  fs::path manifest_path;
  fs::path entry_path;
  std::string project_name;
  std::string cache_key_source;
  std::vector<nebula::frontend::SourceFile> sources;
  // Only complete CLI parses, in the same postorder as sources. Editor
  // module headers are partial and must never reach the type checker.
  std::vector<nebula::frontend::Program> programs;
  // Every exact file image hashed while deriving cache_key_source. Hosted builds
  // re-hash these files after acquiring their output transaction so a change
  // cannot be compiled under an earlier provenance key.
  std::vector<BuildInputFileIdentity> build_input_identities;
  // Hosted include lookup can change when a file or directory is added. These
  // recursive membership identities complement file-content identities.
  std::vector<BuildInputDirectoryIdentity> build_input_directory_identities;
  std::vector<fs::path> host_cxx_sources;
  NativeBuildInputs native_inputs;
};

struct CompilePipelineResult {
  bool has_error = false;
  bool has_warning = false;
  bool has_note = false;
  bool cache_hit = false;
  bool cross_stage_reused = false;
  bool has_cached_cpp = false;
  std::size_t analysis_elapsed_ms = 0;
  std::size_t fn_count = 0;
  std::size_t cfg_nodes = 0;
  std::size_t dead_bindings_removed = 0;
  std::string cached_cpp;
  std::vector<nebula::frontend::Diagnostic> diags;
  std::shared_ptr<std::vector<nebula::frontend::TProgram>> typed_programs;
  std::shared_ptr<nebula::nir::Program> nir_prog;
  std::shared_ptr<nebula::passes::AsyncExplainResult> async_explain;
  std::shared_ptr<nebula::passes::RepOwnerResult> rep_owner;
};

struct CompilePipelineCacheStats {
  std::size_t hits = 0;
  std::size_t misses = 0;
  std::size_t evictions = 0;
  std::size_t cross_stage_candidates = 0;
  std::size_t cross_stage_preflight_to_build = 0;
  std::size_t cross_stage_build_to_preflight = 0;
  std::size_t cross_stage_other = 0;
  std::size_t cross_stage_reused = 0;
  std::size_t cross_stage_reused_preflight_to_build = 0;
  std::size_t cross_stage_reused_build_to_preflight = 0;
  std::size_t cross_stage_reused_other = 0;
  std::size_t cross_stage_saved_ms_estimate = 0;
  std::size_t disk_hits = 0;
  std::size_t disk_misses = 0;
  std::size_t disk_writes = 0;
  std::size_t disk_expired = 0;
  std::size_t disk_evictions = 0;
  std::size_t disk_read_retries = 0;
  std::size_t disk_entries = 0;
  std::size_t entries = 0;
};

struct ArtifactLookupResult {
  std::optional<fs::path> artifact;
  std::vector<nebula::frontend::Diagnostic> diags;
};

void print_version(std::ostream &os);
void print_usage();
bool parse_cli_options(const std::vector<std::string> &args, const std::string &cmd,
                       CliOptions &opt, std::string &err);

int run_command(const std::vector<std::string> &args);
struct CliCommandResult {
  int exit_code = 1;
  int interrupted_signal = 0;
};
AnalysisProfile resolve_profile(BuildMode mode, AnalysisProfile requested);
AnalysisTier resolve_analysis_tier(BuildMode mode, AnalysisTier requested);
bool should_include_lint_in_build_stage(const CliOptions &opt);
class ProjectSources;
CompilePipelineResult run_compile_pipeline(ProjectSources &sources,
                                           const CompilePipelineOptions &opt);
CompilePipelineResult run_compile_pipeline(const std::string &src,
                                           const CompilePipelineOptions &opt);
CompilePipelineResult run_compile_pipeline(const std::vector<nebula::frontend::SourceFile> &sources,
                                           const CompilePipelineOptions &opt);
CompilePipelineCacheStats get_compile_pipeline_cache_stats();
void emit_cache_report(const CliOptions &opt, const CompilePipelineCacheStats &before,
                       std::ostream &os);
void emit_diagnostics(const std::vector<nebula::frontend::Diagnostic> &diags, const CliOptions &opt,
                      std::ostream &os);
nebula::frontend::Diagnostic make_cli_diag(nebula::frontend::Severity severity, std::string code,
                                           std::string message,
                                           nebula::frontend::DiagnosticStage stage,
                                           nebula::frontend::DiagnosticRisk risk,
                                           std::string cause = {}, std::string impact = {},
                                           std::vector<std::string> suggestions = {});
std::optional<nebula::frontend::Diagnostic> validate_runtime_include_root(const CliOptions &opt);
int compile_cpp(
  const CliOptions &opt, const nebula::cli::ResolvedHostedToolchain &toolchain,
  const fs::path &cpp_path, const fs::path &out_bin, CompileFlavor flavor,
  const std::vector<fs::path> &extra_sources = {}, const NativeBuildInputs &native_inputs = {},
  BuildArtifactKind artifact_kind = BuildArtifactKind::Executable,
  const fs::path &public_artifact_path = {},
  const std::optional<fs::path> &import_library_path = std::nullopt,
  nebula::cli::HostedNativeDependencySnapshot *compiled_native_dependencies = nullptr);
std::vector<nebula::cli::HostedNativeDependencyUnit>
plan_hosted_compile_units(const CliOptions &opt,
                          const nebula::cli::ResolvedHostedToolchain &toolchain,
                          CompileFlavor flavor, const fs::path &generated_source,
                          const std::vector<fs::path> &extra_sources,
                          const NativeBuildInputs &native_inputs, BuildArtifactKind artifact_kind);
std::optional<nebula::cli::ResolvedHostedToolchain> resolve_hosted_toolchain_or_emit(
  const CliOptions &opt, BuildArtifactKind artifact_kind, const NativeBuildInputs &native_inputs,
  const nebula::cli::ResolvedHostedToolPaths *expected_paths = nullptr,
  CompilerTerminationSignalScope *termination_signals = nullptr);
std::optional<nebula::cli::ResolvedHostedToolPaths>
resolve_hosted_tool_paths_or_emit(const CliOptions &opt, BuildArtifactKind artifact_kind,
                                  nebula::frontend::DiagnosticStage stage);
bool write_text_file(const fs::path &path, const std::string &text);
fs::path cpp_output_path(const fs::path &source, const CliOptions &opt, const std::string &suffix);
fs::path chosen_artifact_path(const fs::path &source, const CliOptions &opt);
std::string hash_source(std::string_view src);
struct ArtifactBuildKeyResult {
  std::optional<ArtifactBuildKey> value;
  std::string detail;

  [[nodiscard]] bool ok() const noexcept { return value.has_value() && detail.empty(); }
};
struct RuntimeHeaderIdentityResult {
  std::vector<BuildInputFileIdentity> identities;
  std::optional<BuildInputDirectoryIdentity> directory_identity;
  std::string directory_content_sha256;
  std::string detail;

  [[nodiscard]] bool ok() const noexcept {
    return !identities.empty() && directory_identity.has_value() &&
           !directory_content_sha256.empty() && detail.empty();
  }
};
RuntimeHeaderIdentityResult resolve_runtime_header_identities(const CliOptions &opt);
ArtifactBuildKeyResult derive_artifact_build_key_for(
  const CliOptions &opt, AnalysisProfile resolved_profile, const std::string &source_graph_sha256,
  const nebula::cli::ResolvedHostedToolchain &toolchain,
  const RuntimeHeaderIdentityResult &runtime_headers,
  const nebula::cli::HostedNativeDependencySnapshot &native_dependencies);
ArtifactBuildKeyResult derive_freestanding_artifact_build_key_for(
  const CliOptions &opt, AnalysisProfile resolved_profile, const std::string &source_graph_sha256,
  const nebula::cli::ResolvedFreestandingToolchain &toolchain);
ArtifactLookupResult resolve_no_build_artifact(const fs::path &source_file, const CliOptions &opt);
bool read_source(const fs::path &file, std::string &out,
                 std::vector<nebula::frontend::Diagnostic> &diags,
                 nebula::frontend::DiagnosticStage stage);
int run_preflight_if_enabled(const fs::path &file, ProjectSources &sources,
                             const std::string &cache_key_source, const CliOptions &opt);

int cmd_check(const fs::path &file, const CliOptions &opt);
CliCommandResult cmd_build(const fs::path &file, const CliOptions &opt);
int cmd_run(const fs::path &file, const CliOptions &opt);
int cmd_test(const CliOptions &opt);
int cmd_bench(const CliOptions &opt);
int cmd_new(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_add(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_publish(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_fetch(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_update(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_fmt(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_explain(const std::vector<std::string> &args, const CliOptions &opt);
int cmd_lsp(const std::vector<std::string> &args, const CliOptions &opt);
