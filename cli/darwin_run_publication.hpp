#pragma once

#include "cli/artifact_digest.hpp"
#include "cli/artifact_metadata.hpp"
#include "cli/executable_lease_fd.hpp"

#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <filesystem>
#include <string>
#include <sys/stat.h>
#include <unistd.h>

namespace nebula::cli::lease_detail {

struct RunPublication {
  enum class State { Locked, Fresh, Failed };
  State state;
  std::string reason;
};

inline bool owner_controlled(mode_t mode) {
  // Owner rwx. Group and other may have read and search only.
  return (mode & 07722) == 0700;
}

// Keep persistent files under an owner-only directory, even when the
// build uses the ordinary 022 umask. The temporary executable must stay
// beside the public artifact for loader-relative dependencies.
class RunDirectory {
public:
  int get() const { return directory_.get(); }

  bool acquire(int parent, std::string &error) {
    if (::mkdirat(parent, name, 0700) != 0 && errno != EEXIST) {
      error = "create run directory: " + std::string(std::strerror(errno));
      return false;
    }
    directory_.reset(::openat(parent, name, O_DIRECTORY | O_RDONLY | O_NOFOLLOW | O_CLOEXEC));
    if (!directory_.valid()) {
      error = "open run directory: " + std::string(std::strerror(errno));
      return false;
    }
    return validate(parent, error);
  }

  bool validate(int parent, std::string &error) const {
    struct stat entry{}, opened{}, output{};
    if (::fstatat(parent, name, &entry, AT_SYMLINK_NOFOLLOW) != 0 || ::fstat(get(), &opened) != 0 ||
        ::fstat(parent, &output) != 0 || !S_ISDIR(entry.st_mode) || opened.st_uid != ::geteuid() ||
        (opened.st_mode & 07777) != 0700 || opened.st_flags != 0 || entry.st_dev != opened.st_dev ||
        entry.st_ino != opened.st_ino || output.st_dev != opened.st_dev ||
        output.st_uid != opened.st_uid || !owner_controlled(output.st_mode)) {
      error = "run directory identity or permissions changed";
      return false;
    }
    return true;
  }

  bool close(std::string &error) { return directory_.close(error, "close run directory"); }

private:
  static constexpr auto name = ".nebula-run";
  UniqueFd directory_;
};

// This selects storage for an already verified, supervised execution. No
// sidecar is an execution credential. Lock the metadata inode before even
// inspecting the rotating slot: both of its names can change in one run.
// This is independent of the publisher's transaction locks. No writer or
// concurrent invocation needs to wait for a user program to finish.
inline RunPublication lock_run_publication(int parent_fd, const std::filesystem::path &artifact,
                                           const FileDigest &digest, UniqueFd &guard) {
  using State = RunPublication::State;
  struct stat parent{};
  if (::fstat(parent_fd, &parent) != 0)
    return {State::Failed, "inspect output directory: " + std::string(std::strerror(errno))};
  if (!S_ISDIR(parent.st_mode) || parent.st_uid != ::geteuid() ||
      !owner_controlled(parent.st_mode) || parent.st_flags != 0)
    return {State::Fresh, "outside an owner-controlled output directory"};

  const auto owned_file = [&](const struct stat &info) {
    return S_ISREG(info.st_mode) && info.st_uid == parent.st_uid && info.st_nlink == 1 &&
           info.st_flags == 0;
  };
  const auto private_metadata = [&](const struct stat &info) {
    return owned_file(info) && (info.st_mode & 07777) == 0600;
  };
  const auto name = artifact.filename();
  const auto sidecar = artifact_metadata_path(name);
  struct stat program{}, before{};
  if (::fstatat(parent_fd, name.c_str(), &program, AT_SYMLINK_NOFOLLOW) != 0 ||
      !owned_file(program) || !owner_controlled(program.st_mode) ||
      ::fstatat(parent_fd, sidecar.c_str(), &before, AT_SYMLINK_NOFOLLOW) != 0 ||
      !private_metadata(before))
    return {State::Fresh, "no private build pair"};

  guard.reset(::openat(parent_fd, sidecar.c_str(),
                       O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW | O_EXLOCK));
  if (!guard.valid()) {
    if (errno == EWOULDBLOCK)
      return {State::Fresh, "busy slot"};
    if (errno == ENOTSUP)
      return {State::Fresh, "publication locks unavailable"};
    return {State::Failed, "lock run metadata: " + std::string(std::strerror(errno))};
  }
  struct stat bound{}, after{};
  if (::fstat(guard.get(), &bound) != 0 || !private_metadata(bound) ||
      bound.st_dev != before.st_dev || bound.st_ino != before.st_ino)
    return {State::Failed, "run metadata changed before locking"};
  const auto metadata = read_artifact_metadata(artifact);
  if (::fstatat(parent_fd, sidecar.c_str(), &after, AT_SYMLINK_NOFOLLOW) != 0 ||
      !private_metadata(after) || after.st_dev != bound.st_dev || after.st_ino != bound.st_ino)
    return {State::Failed, "run metadata changed while locked"};
  if (!metadata.ok() || metadata.value->build.artifact_kind != "executable" ||
      metadata.value->build.runtime_profile != "hosted" || metadata.value->build.no_std ||
      metadata.value->build.target != "host" || metadata.value->content.size != digest.size ||
      metadata.value->content.sha256 != digest.sha256)
    return {State::Fresh, "no matching hosted metadata"};
  return {State::Locked, {}};
}
} // namespace nebula::cli::lease_detail
