#include "cli/local_registry_transaction.hpp"

#include "cli/local_registry_filesystem_internal.hpp"
#include "cli/local_registry_lock.hpp"

#include <atomic>
#include <chrono>
#include <limits>
#include <memory>
#include <optional>
#include <sstream>
#include <system_error>
#include <utility>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <unistd.h>
#endif

namespace nebula::cli {
namespace {

namespace fs = std::filesystem;
namespace registry_fs = local_registry_internal;

bool is_missing_status(const fs::file_status &status, const std::error_code &error) {
  return status.type() == fs::file_type::not_found || error == std::errc::no_such_file_or_directory;
}

std::string unique_token() {
  static std::atomic<std::uint64_t> sequence{0U};
  const std::uint64_t process_id =
#if defined(_WIN32)
    static_cast<std::uint64_t>(::GetCurrentProcessId());
#else
    static_cast<std::uint64_t>(::getpid());
#endif
  const std::uint64_t monotonic_bits =
    static_cast<std::uint64_t>(std::chrono::steady_clock::now().time_since_epoch().count());
  const std::uint64_t sequence_bits = sequence.fetch_add(1U, std::memory_order_relaxed);
  std::ostringstream encoded;
  encoded << std::hex << process_id << '-' << monotonic_bits << '-' << sequence_bits;
  return encoded.str();
}

struct TransactionPaths {
  fs::path staging;
  fs::path backup;
};

std::optional<TransactionPaths> create_transaction_paths(const fs::path &registry_root,
                                                         std::string &detail) {
  for (std::size_t attempt = 0U; attempt < 128U; ++attempt) {
    const std::string token = unique_token();
    const fs::path staging = registry_root / (".nebula-publish-stage-" + token);
    const fs::path backup = registry_root / (".nebula-publish-backup-" + token);
    bool staging_exists = false;
    if (!registry_fs::create_private_directory(staging, staging_exists, detail))
      return std::nullopt;
    if (staging_exists)
      continue;

    std::error_code backup_error;
    const fs::file_status backup_status = fs::symlink_status(backup, backup_error);
    if (!is_missing_status(backup_status, backup_error)) {
      std::string cleanup_detail;
      if (!registry_fs::cleanup_tree(staging, cleanup_detail)) {
        detail = "unique backup path collided; " + cleanup_detail;
        return std::nullopt;
      }
      if (backup_error) {
        detail = "failed to inspect unique backup path: " + backup_error.message();
        return std::nullopt;
      }
      continue;
    }
    if (!registry_fs::validate_existing_private_directory(staging, detail)) {
      std::string cleanup_detail;
      (void)registry_fs::cleanup_tree(staging, cleanup_detail);
      if (!cleanup_detail.empty())
        registry_fs::append_detail(detail, cleanup_detail);
      return std::nullopt;
    }
    return TransactionPaths{staging, backup};
  }
  detail = "failed to allocate a unique registry staging directory after 128 attempts";
  return std::nullopt;
}

#if defined(NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING)
std::atomic<unsigned> injected_faults{0U};

bool take_fault(local_registry_transaction_testing::Fault fault) noexcept {
  const unsigned bit = 1U << static_cast<unsigned>(fault);
  unsigned current = injected_faults.load(std::memory_order_acquire);
  while ((current & bit) != 0U) {
    if (injected_faults.compare_exchange_weak(current, current & ~bit, std::memory_order_acq_rel,
                                              std::memory_order_acquire)) {
      return true;
    }
  }
  return false;
}
#endif

} // namespace

LocalRegistryPublishResult publish_local_registry_package(const LocalRegistryPublishPlan &plan) {
  LocalRegistryPublishResult result;
  result.published_root = plan.registry_root / plan.identity.registry_relative_path();
  if (plan.registry_root.empty() || !plan.registry_root.is_absolute() || plan.source_root.empty() ||
      !plan.source_root.is_absolute()) {
    result.error = registry_fs::make_error(
      LocalRegistryTransactionErrorCode::InvalidPlan, "validate local registry publish plan",
      plan.registry_root, "registry and source roots must be absolute paths");
    return result;
  }

  LocalRegistryPackageLockBeginResult acquired =
    acquire_local_registry_package_lock(plan.registry_root, plan.identity);
  if (!acquired.ok()) {
    result.error = std::move(acquired.error);
    return result;
  }
  std::unique_ptr<LocalRegistryPackageLock> package_lock = std::move(acquired.lock);
  auto finish = [&](LocalRegistryPublishResult current) {
    LocalRegistryTransactionError release_error = package_lock->release();
    if (release_error.code != LocalRegistryTransactionErrorCode::None) {
      if (current.error.code != LocalRegistryTransactionErrorCode::None) {
        registry_fs::append_detail(release_error.detail,
                                   "primary operation failed: " + current.error.operation + ": " +
                                     current.error.detail);
      }
      current.error = std::move(release_error);
    }
    return current;
  };

  std::string detail;
  const fs::path package_parent = plan.registry_root / plan.identity.name();
  if (!registry_fs::ensure_plain_directory(package_parent, detail)) {
    result.error =
      registry_fs::make_error(LocalRegistryTransactionErrorCode::UnsafePath,
                              "prepare registry package parent", package_parent, std::move(detail));
    return finish(std::move(result));
  }
  std::optional<TransactionPaths> paths = create_transaction_paths(plan.registry_root, detail);
  if (!paths.has_value()) {
    result.error = registry_fs::make_error(LocalRegistryTransactionErrorCode::Io,
                                           "allocate registry publish staging", plan.registry_root,
                                           std::move(detail));
    return finish(std::move(result));
  }

  auto fail_with_staging_cleanup = [&](LocalRegistryTransactionError primary) {
    std::string cleanup_detail;
    if (!registry_fs::cleanup_tree(paths->staging, cleanup_detail)) {
      registry_fs::append_detail(cleanup_detail, "primary operation failed: " + primary.operation +
                                                   ": " + primary.detail);
      result.error = registry_fs::make_error(LocalRegistryTransactionErrorCode::CleanupIncomplete,
                                             "clean registry publish staging", paths->staging,
                                             std::move(cleanup_detail));
    } else {
      result.error = std::move(primary);
    }
    return finish(std::move(result));
  };

  LocalRegistryStagePlan stage_plan;
  stage_plan.source_root = plan.source_root;
  stage_plan.source_files = plan.source_files;
  stage_plan.generated_files = plan.generated_files;
  stage_plan.limits = plan.limits;
  LocalRegistryTreeSnapshotResult staged = stage_local_registry_tree(stage_plan, paths->staging);
  if (!staged.ok())
    return fail_with_staging_cleanup(std::move(staged.error));

  std::error_code target_error;
  const fs::file_status target_status = fs::symlink_status(result.published_root, target_error);
  const bool target_exists = !is_missing_status(target_status, target_error);
  if (target_error && !is_missing_status(target_status, target_error)) {
    return fail_with_staging_cleanup(registry_fs::make_error(
      LocalRegistryTransactionErrorCode::Io, "inspect registry package target",
      result.published_root, target_error.message()));
  }

  if (!target_exists) {
    std::error_code install_error;
    fs::rename(paths->staging, result.published_root, install_error);
    if (install_error) {
      return fail_with_staging_cleanup(registry_fs::make_error(
        LocalRegistryTransactionErrorCode::Publication, "install new registry package",
        result.published_root, install_error.message()));
    }
    result.disposition = LocalRegistryPublishDisposition::Published;
    return finish(std::move(result));
  }

  if (fs::is_symlink(target_status) || !fs::is_directory(target_status)) {
    return fail_with_staging_cleanup(registry_fs::make_error(
      LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry package target",
      result.published_root, "registry package target is not a plain directory"));
  }
#if defined(_WIN32)
  if (registry_fs::path_is_reparse_point(result.published_root, detail)) {
    return fail_with_staging_cleanup(registry_fs::make_error(
      LocalRegistryTransactionErrorCode::UnsafePath, "inspect registry package target",
      result.published_root, std::move(detail)));
  }
#endif
  LocalRegistryTreeSnapshotResult existing =
    snapshot_local_registry_tree(result.published_root, plan.limits);
  if (!existing.ok())
    return fail_with_staging_cleanup(std::move(existing.error));
  if (existing.value->content_sha256 == staged.value->content_sha256) {
    if (!registry_fs::cleanup_tree(paths->staging, detail)) {
      result.error = registry_fs::make_error(LocalRegistryTransactionErrorCode::CleanupIncomplete,
                                             "clean unchanged registry staging", paths->staging,
                                             std::move(detail));
      return finish(std::move(result));
    }
    result.disposition = LocalRegistryPublishDisposition::Unchanged;
    return finish(std::move(result));
  }
  if (!plan.force) {
    return fail_with_staging_cleanup(registry_fs::make_error(
      LocalRegistryTransactionErrorCode::AlreadyExists, "publish immutable registry package",
      result.published_root,
      "registry package already exists with different bounded tree contents"));
  }

  std::error_code backup_error;
  fs::rename(result.published_root, paths->backup, backup_error);
  if (backup_error) {
    return fail_with_staging_cleanup(registry_fs::make_error(
      LocalRegistryTransactionErrorCode::Publication, "preserve existing registry package",
      result.published_root, backup_error.message()));
  }
  std::error_code install_error;
#if defined(NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING)
  if (take_fault(local_registry_transaction_testing::Fault::InstallStaging)) {
    install_error = std::make_error_code(std::errc::io_error);
  } else
#endif
  {
    fs::rename(paths->staging, result.published_root, install_error);
  }
  if (install_error) {
    std::error_code rollback_error;
#if defined(NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING)
    if (take_fault(local_registry_transaction_testing::Fault::RestoreBackup)) {
      rollback_error = std::make_error_code(std::errc::io_error);
    } else
#endif
    {
      fs::rename(paths->backup, result.published_root, rollback_error);
    }
    std::string staging_cleanup;
    const bool staging_clean = registry_fs::cleanup_tree(paths->staging, staging_cleanup);
    if (rollback_error) {
      detail = "failed to install staged package: " + install_error.message() +
               "; failed to restore preserved package: " + rollback_error.message();
      if (!staging_clean)
        registry_fs::append_detail(detail, staging_cleanup);
      result.error = registry_fs::make_error(LocalRegistryTransactionErrorCode::RollbackIncomplete,
                                             "rollback registry package replacement", paths->backup,
                                             std::move(detail));
      return finish(std::move(result));
    }
    if (!staging_clean) {
      detail = "staged package install failed: " + install_error.message();
      registry_fs::append_detail(detail, staging_cleanup);
      result.error = registry_fs::make_error(LocalRegistryTransactionErrorCode::CleanupIncomplete,
                                             "clean failed registry package replacement",
                                             paths->staging, std::move(detail));
      return finish(std::move(result));
    }
    result.error = registry_fs::make_error(
      LocalRegistryTransactionErrorCode::Publication, "install staged registry package",
      result.published_root,
      "staged package install failed and the preserved package was restored: " +
        install_error.message());
    return finish(std::move(result));
  }

  bool injected_backup_failure = false;
#if defined(NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING)
  injected_backup_failure = take_fault(local_registry_transaction_testing::Fault::RemoveBackup);
#endif
  if (injected_backup_failure || !registry_fs::cleanup_tree(paths->backup, detail)) {
    if (injected_backup_failure)
      detail = "injected preserved-package cleanup failure";
    result.disposition = LocalRegistryPublishDisposition::Replaced;
    result.error = registry_fs::make_error(LocalRegistryTransactionErrorCode::CleanupIncomplete,
                                           "remove preserved registry package", paths->backup,
                                           std::move(detail));
    return finish(std::move(result));
  }
  result.disposition = LocalRegistryPublishDisposition::Replaced;
  return finish(std::move(result));
}

#if defined(NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING)
namespace local_registry_transaction_testing {

void fail_next(Fault fault) noexcept {
  injected_faults.fetch_or(1U << static_cast<unsigned>(fault), std::memory_order_release);
}

} // namespace local_registry_transaction_testing
#endif

} // namespace nebula::cli
