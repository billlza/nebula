#include "../../cli/local_registry_lock.hpp"
#include "../../cli/local_registry_transaction.hpp"

#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace {

namespace fs = std::filesystem;
using nebula::cli::LocalRegistryPublishDisposition;
using nebula::cli::LocalRegistryPublishPlan;
using nebula::cli::LocalRegistryTransactionErrorCode;
using nebula::cli::PackageIdentity;

void expect(bool condition, std::string_view label, int &failures) {
  if (condition)
    return;
  std::cerr << "FAIL: " << label << '\n';
  ++failures;
}

bool write_file(const fs::path &path, std::string_view contents) {
  std::error_code error;
  fs::create_directories(path.parent_path(), error);
  if (error)
    return false;
  std::ofstream output(path, std::ios::binary | std::ios::trunc);
  output.write(contents.data(), static_cast<std::streamsize>(contents.size()));
  output.close();
  return static_cast<bool>(output);
}

std::string read_file(const fs::path &path) {
  std::ifstream input(path, std::ios::binary);
  return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

PackageIdentity identity(std::string_view name, std::string_view version) {
  auto validated = nebula::cli::validate_package_identity(name, version);
  if (!validated.ok())
    throw std::runtime_error(validated.detail);
  return *validated.value;
}

LocalRegistryPublishPlan make_plan(const fs::path &registry, const fs::path &source,
                                   const PackageIdentity &package_identity, bool force = false) {
  LocalRegistryPublishPlan plan(registry, package_identity, source);
  plan.source_files.push_back({source / "src" / "lib.nb", "src/lib.nb"});
  plan.generated_files.push_back({"nebula.toml", "manifest\n"});
  plan.generated_files.push_back({"nebula-package.toml", "metadata\n"});
  plan.force = force;
  return plan;
}

std::size_t transaction_residue_count(const fs::path &registry) {
  std::error_code error;
  std::size_t count = 0U;
  for (const fs::directory_entry &entry : fs::directory_iterator(registry, error)) {
    if (error)
      return static_cast<std::size_t>(-1);
    const std::string name = entry.path().filename().string();
    if (name.starts_with(".nebula-publish-stage-") || name.starts_with(".nebula-publish-backup-")) {
      ++count;
    }
  }
  return count;
}

constexpr int kBusyProbeExitCode = 73;

int lock_probe(const fs::path &registry, std::string_view name, std::string_view version) {
  const PackageIdentity package_identity = identity(name, version);
  auto acquired = nebula::cli::acquire_local_registry_package_lock(registry, package_identity);
  if (!acquired.ok()) {
    return acquired.error.code == LocalRegistryTransactionErrorCode::Busy ? kBusyProbeExitCode : 74;
  }
  const auto release_error = acquired.lock->release();
  return release_error.code == LocalRegistryTransactionErrorCode::None ? 0 : 75;
}

#if defined(_WIN32)
std::wstring quote_windows_argument(std::wstring_view argument) {
  std::wstring quoted = L"\"";
  std::size_t backslashes = 0U;
  for (const wchar_t character : argument) {
    if (character == L'\\') {
      ++backslashes;
      continue;
    }
    if (character == L'\"') {
      quoted.append(backslashes * 2U + 1U, L'\\');
      quoted.push_back(character);
      backslashes = 0U;
      continue;
    }
    quoted.append(backslashes, L'\\');
    backslashes = 0U;
    quoted.push_back(character);
  }
  quoted.append(backslashes * 2U, L'\\');
  quoted.push_back(L'\"');
  return quoted;
}

int run_lock_probe(const fs::path &executable, const fs::path &registry,
                   const PackageIdentity &package_identity) {
  std::wstring command = quote_windows_argument(executable.wstring()) + L" --lock-probe " +
                         quote_windows_argument(registry.wstring()) + L" " +
                         quote_windows_argument(fs::path(package_identity.name()).wstring()) +
                         L" " +
                         quote_windows_argument(fs::path(package_identity.version()).wstring());
  STARTUPINFOW startup{};
  startup.cb = sizeof(startup);
  PROCESS_INFORMATION process{};
  if (::CreateProcessW(executable.c_str(), command.data(), nullptr, nullptr, FALSE, 0, nullptr,
                       nullptr, &startup, &process) == 0) {
    return 76;
  }
  (void)::WaitForSingleObject(process.hProcess, INFINITE);
  DWORD exit_code = 76U;
  (void)::GetExitCodeProcess(process.hProcess, &exit_code);
  (void)::CloseHandle(process.hThread);
  (void)::CloseHandle(process.hProcess);
  return static_cast<int>(exit_code);
}
#else
int run_lock_probe(const fs::path &executable, const fs::path &registry,
                   const PackageIdentity &package_identity) {
  const pid_t child = ::fork();
  if (child < 0)
    return 76;
  if (child == 0) {
    ::execl(executable.c_str(), executable.c_str(), "--lock-probe", registry.c_str(),
            package_identity.name().c_str(), package_identity.version().c_str(),
            static_cast<char *>(nullptr));
    ::_exit(127);
  }
  int status = 0;
  if (::waitpid(child, &status, 0) != child || !WIFEXITED(status))
    return 76;
  return WEXITSTATUS(status);
}
#endif

} // namespace

int main(int argc, char **argv) {
  if (argc == 5 && std::string_view(argv[1]) == "--lock-probe")
    return lock_probe(fs::path(argv[2]), argv[3], argv[4]);

  int failures = 0;
  const fs::path executable = fs::absolute(argv[0]).lexically_normal();
  const fs::path root =
    fs::temp_directory_path() /
    ("nebula-local-registry-transaction-" +
     std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  const fs::path registry = root / "registry";
  const fs::path source = root / "source";
  std::error_code error;
  fs::create_directories(registry, error);
  expect(!error && write_file(source / "src" / "lib.nb", "version-one\n"),
         "prepare transaction fixture", failures);

  const PackageIdentity package_identity = identity("transaction-pkg", "1.0.0");
  const fs::path published = registry / package_identity.registry_relative_path();
  auto first =
    nebula::cli::publish_local_registry_package(make_plan(registry, source, package_identity));
  expect(first.ok() && first.disposition == LocalRegistryPublishDisposition::Published,
         "initial publish", failures);
  expect(read_file(published / "src" / "lib.nb") == "version-one\n", "initial published bytes",
         failures);

  auto unchanged =
    nebula::cli::publish_local_registry_package(make_plan(registry, source, package_identity));
  expect(unchanged.ok() && unchanged.disposition == LocalRegistryPublishDisposition::Unchanged,
         "identical publish is idempotent", failures);

  auto held = nebula::cli::acquire_local_registry_package_lock(registry, package_identity);
  expect(held.ok(), "acquire package lock", failures);
  if (held.ok()) {
    expect(run_lock_probe(executable, registry, package_identity) == kBusyProbeExitCode,
           "cross-process package publisher observes exclusive lock", failures);
    auto busy =
      nebula::cli::publish_local_registry_package(make_plan(registry, source, package_identity));
    expect(!busy.ok() && busy.error.code == LocalRegistryTransactionErrorCode::Busy,
           "second package publisher observes exclusive lock", failures);
    const auto release_error = held.lock->release();
    expect(release_error.code == LocalRegistryTransactionErrorCode::None, "release package lock",
           failures);
  }
  auto reader = nebula::cli::acquire_local_registry_package_read_lease(registry, package_identity);
  expect(reader.ok(), "acquire registry read lease", failures);
  if (reader.ok()) {
    auto second_reader =
      nebula::cli::acquire_local_registry_package_read_lease(registry, package_identity);
    expect(second_reader.ok(), "registry read leases are shared", failures);
    expect(run_lock_probe(executable, registry, package_identity) == kBusyProbeExitCode,
           "read lease blocks cross-process package replacement", failures);
    if (second_reader.ok())
      expect(second_reader.lock->release().code == LocalRegistryTransactionErrorCode::None,
             "release second registry read lease", failures);
    expect(reader.lock->release().code == LocalRegistryTransactionErrorCode::None,
           "release registry read lease", failures);
  }

  expect(write_file(source / "src" / "lib.nb", "version-two\n"), "mutate package source", failures);
  auto immutable =
    nebula::cli::publish_local_registry_package(make_plan(registry, source, package_identity));
  expect(!immutable.ok() &&
           immutable.error.code == LocalRegistryTransactionErrorCode::AlreadyExists,
         "changed package is immutable without force", failures);
  expect(read_file(published / "src" / "lib.nb") == "version-one\n",
         "immutable rejection preserves old package", failures);

  nebula::cli::local_registry_transaction_testing::fail_next(
    nebula::cli::local_registry_transaction_testing::Fault::InstallStaging);
  auto rolled_back = nebula::cli::publish_local_registry_package(
    make_plan(registry, source, package_identity, true));
  expect(!rolled_back.ok() &&
           rolled_back.error.code == LocalRegistryTransactionErrorCode::Publication,
         "injected install failure is reported", failures);
  expect(read_file(published / "src" / "lib.nb") == "version-one\n",
         "install failure restores preserved package", failures);
  expect(transaction_residue_count(registry) == 0U, "successful rollback cleans transaction state",
         failures);

  auto replaced = nebula::cli::publish_local_registry_package(
    make_plan(registry, source, package_identity, true));
  expect(replaced.ok() && replaced.disposition == LocalRegistryPublishDisposition::Replaced,
         "forced replacement", failures);
  expect(read_file(published / "src" / "lib.nb") == "version-two\n",
         "forced replacement publishes new bytes", failures);

  expect(write_file(source / "src" / "lib.nb", "version-three\n"),
         "prepare cleanup failure fixture", failures);
  nebula::cli::local_registry_transaction_testing::fail_next(
    nebula::cli::local_registry_transaction_testing::Fault::RemoveBackup);
  auto cleanup_failure = nebula::cli::publish_local_registry_package(
    make_plan(registry, source, package_identity, true));
  expect(!cleanup_failure.ok() &&
           cleanup_failure.disposition == LocalRegistryPublishDisposition::Replaced &&
           cleanup_failure.error.code == LocalRegistryTransactionErrorCode::CleanupIncomplete,
         "backup cleanup failure is explicit", failures);
  expect(read_file(published / "src" / "lib.nb") == "version-three\n",
         "cleanup uncertainty does not expose a partial package", failures);
  expect(transaction_residue_count(registry) == 1U,
         "cleanup failure preserves the complete backup for inspection", failures);
  for (const fs::directory_entry &entry : fs::directory_iterator(registry, error)) {
    if (entry.path().filename().string().starts_with(".nebula-publish-backup-"))
      fs::remove_all(entry.path(), error);
  }
  expect(!error, "clean injected backup residue", failures);

  expect(write_file(source / "src" / "lib.nb", "version-four\n"),
         "prepare rollback failure fixture", failures);
  nebula::cli::local_registry_transaction_testing::fail_next(
    nebula::cli::local_registry_transaction_testing::Fault::InstallStaging);
  nebula::cli::local_registry_transaction_testing::fail_next(
    nebula::cli::local_registry_transaction_testing::Fault::RestoreBackup);
  auto rollback_failure = nebula::cli::publish_local_registry_package(
    make_plan(registry, source, package_identity, true));
  expect(!rollback_failure.ok() &&
           rollback_failure.error.code == LocalRegistryTransactionErrorCode::RollbackIncomplete,
         "rollback failure is explicit", failures);
  expect(!fs::exists(published), "rollback failure exposes no partial target", failures);
  fs::path preserved_backup;
  for (const fs::directory_entry &entry : fs::directory_iterator(registry, error)) {
    if (entry.path().filename().string().starts_with(".nebula-publish-backup-"))
      preserved_backup = entry.path();
  }
  expect(!preserved_backup.empty() &&
           read_file(preserved_backup / "src" / "lib.nb") == "version-three\n",
         "rollback failure retains the complete old package", failures);
  if (!preserved_backup.empty())
    fs::rename(preserved_backup, published, error);
  expect(!error, "restore injected rollback fixture", failures);

  const PackageIdentity bounded_identity = identity("bounded-pkg", "1.0.0");
  LocalRegistryPublishPlan bounded = make_plan(registry, source, bounded_identity);
  bounded.limits.max_file_bytes = 4U;
  auto bounded_failure = nebula::cli::publish_local_registry_package(bounded);
  expect(!bounded_failure.ok() &&
           bounded_failure.error.code == LocalRegistryTransactionErrorCode::LimitExceeded,
         "per-file snapshot limit", failures);
  expect(!fs::exists(registry / bounded_identity.registry_relative_path()),
         "limit failure publishes no package", failures);

  const PackageIdentity path_identity = identity("bounded-pkg", "1.0.1");
  LocalRegistryPublishPlan path_bounded = make_plan(registry, source, path_identity);
  path_bounded.limits.max_relative_path_bytes = 8U;
  auto path_failure = nebula::cli::publish_local_registry_package(path_bounded);
  expect(!path_failure.ok() &&
           path_failure.error.code == LocalRegistryTransactionErrorCode::LimitExceeded,
         "relative-path snapshot limit", failures);

  const PackageIdentity entry_identity = identity("bounded-pkg", "1.0.2");
  LocalRegistryPublishPlan entry_bounded = make_plan(registry, source, entry_identity);
  entry_bounded.limits.max_entries = 3U;
  auto entry_failure = nebula::cli::publish_local_registry_package(entry_bounded);
  expect(!entry_failure.ok() &&
           entry_failure.error.code == LocalRegistryTransactionErrorCode::LimitExceeded,
         "entry-count snapshot limit", failures);

  const PackageIdentity total_identity = identity("bounded-pkg", "1.0.3");
  LocalRegistryPublishPlan total_bounded = make_plan(registry, source, total_identity);
  total_bounded.limits.max_file_bytes = 64U;
  total_bounded.limits.max_total_file_bytes = 20U;
  auto total_failure = nebula::cli::publish_local_registry_package(total_bounded);
  expect(!total_failure.ok() &&
           total_failure.error.code == LocalRegistryTransactionErrorCode::LimitExceeded,
         "total-content snapshot limit", failures);

#if !defined(_WIN32)
  const PackageIdentity unsafe_identity = identity("unsafe-pkg", "1.0.0");
  const fs::path unsafe_source = root / "unsafe-source";
  fs::create_directories(unsafe_source / "src", error);
  fs::create_symlink(source / "src" / "lib.nb", unsafe_source / "src" / "lib.nb", error);
  if (!error) {
    auto unsafe = nebula::cli::publish_local_registry_package(
      make_plan(registry, unsafe_source, unsafe_identity));
    expect(!unsafe.ok() && unsafe.error.code == LocalRegistryTransactionErrorCode::UnsafePath,
           "source symlink rejection", failures);
  }

  const PackageIdentity special_identity = identity("special-pkg", "1.0.0");
  const fs::path special_source = root / "special-source";
  fs::create_directories(special_source / "src", error);
  const int fifo_result = ::mkfifo((special_source / "src" / "lib.nb").c_str(), 0600);
  if (fifo_result == 0) {
    auto special = nebula::cli::publish_local_registry_package(
      make_plan(registry, special_source, special_identity));
    expect(!special.ok() && special.error.code == LocalRegistryTransactionErrorCode::UnsafePath,
           "source special-file rejection", failures);
  }

  const fs::path lock_path = registry / ".nebula-publish-locks" / package_identity.name() /
                             (package_identity.version() + ".lock");
  fs::remove(lock_path, error);
  fs::create_symlink(source / "src" / "lib.nb", lock_path, error);
  if (!error) {
    auto unsafe_lock = nebula::cli::acquire_local_registry_package_lock(registry, package_identity);
    expect(!unsafe_lock.ok() &&
             unsafe_lock.error.code == LocalRegistryTransactionErrorCode::UnsafePath,
           "lock-file symlink rejection", failures);
    fs::remove(lock_path, error);
  }

  const fs::path staging_probe = root / "staging-probe";
  const fs::path staging_outside = root / "staging-outside";
  fs::create_directories(staging_probe, error);
  fs::create_directories(staging_outside, error);
  fs::create_symlink(staging_outside, staging_probe / "redirect", error);
  if (!error) {
    nebula::cli::LocalRegistryStagePlan stage_plan;
    stage_plan.source_root = source;
    stage_plan.generated_files.push_back({"redirect/generated.toml", "do-not-write\n"});
    auto unsafe_staging = nebula::cli::stage_local_registry_tree(stage_plan, staging_probe);
    expect(!unsafe_staging.ok() &&
             unsafe_staging.error.code == LocalRegistryTransactionErrorCode::UnsafePath,
           "staging-directory symlink rejection", failures);
    expect(!fs::exists(staging_outside / "generated.toml"),
           "staging symlink rejection writes nothing outside staging", failures);
  }
#endif

  fs::remove_all(root, error);
  expect(!error, "clean transaction fixture", failures);
  if (failures != 0) {
    std::cerr << failures << " local registry transaction test(s) failed\n";
    return 1;
  }
  std::cout << "local registry transaction tests passed\n";
  return 0;
}
