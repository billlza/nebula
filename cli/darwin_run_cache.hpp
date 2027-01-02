#pragma once

#include "cli/darwin_run_publication.hpp"
#include "cli/executable_lease_fd.hpp"
#include "cli/private_execution_names.hpp"
#include "cli/termination_signal.hpp"
#include "cli/verified_executable_lease.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <mach-o/loader.h>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <sys/acl.h>
#include <sys/attr.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <utility>

namespace nebula::cli::lease_detail {

// A bounded cache for repeated local runs. The normal acquisition
// policy has already copied and hashed the current executable. Nothing in
// this cache authorizes a run on its own. Mutations operate through bound
// directory descriptors on the same filesystem under the same-UID
// trust model as the ordinary execution lease.
class RunCache final {
public:
  RunCache(int parent, const std::filesystem::path &name, UniqueFd &live, struct stat &identity,
           const std::filesystem::path &artifact, const FileDigest &expected,
           RunCacheStatus &status)
      : parent_(parent), active_(name), live_(live), identity_(identity), artifact_(artifact),
        digest_(expected), status_(status),
        slot_("." + artifact.filename().string() + "." + version()),
        prefix_(std::string(version()) + ":" + artifact.filename().string() + ":"),
        marker_(prefix_ + expected.sha256) {}

  ~RunCache() {
    if (reserved_ && !remove_reservation())
      std::fputs("nebula: run cache reservation cleanup failed during unwinding\n", stderr);
  }

  HostProcessResult run(VerifiedExecutableLease &lease, HostProcessRequest request) {
    HostProcessResult result;
    auto &event = status_.event;
    const auto *signals = request.termination_signals;
    if (!request.timeout_milliseconds || !signals || !signals->ready_for_execution()) {
      result.infrastructure_error = "run cache requires bounded, supervised execution";
      return result;
    }
    const bool prepared = prepare();
    if (fresh_only_ && !close_slots()) {
      status_.cleanup_complete = false;
      fresh_only_ = false;
    }
    if ((prepared || fresh_only_) && !signals->intercepted_signal()) {
      event = fresh_only_ ? "fresh, " + reason_ : warm_ ? "hit" : retired_ ? "refresh" : "miss";
      result = lease.execute_request(std::move(request));
      if (fresh_only_)
        return result;
      if (result.succeeded() && result.containment == HostProcessContainment::Confirmed &&
          !signals->intercepted_signal()) {
        if (retain())
          event += ", retained";
        else
          event += ", program ran but retention failed";
      } else {
        // On a hit the idle slot already holds the independently verified
        // fresh copy. Never return a failed execution's inode to the slot.
        event += result.started ? ", executed copy discarded" : ", launch failed";
      }
    } else if (error_.empty()) {
      error_ = "interrupted before cached launch";
    }
    if (reserved_ && !remove_reservation()) {
      status_.cleanup_complete = false;
      if (!error_.empty())
        error_ += "; ";
      error_ += "could not retire owned cache reservation";
    }
    if (!close_slots()) {
      status_.cleanup_complete = false;
      event += ", close failed";
    }
    if (!error_.empty()) {
      if (!result.infrastructure_error.empty())
        result.infrastructure_error += "; ";
      result.infrastructure_error += "run cache: " + error_;
    }
    return result;
  }

private:
  static constexpr auto tag = "org.nebula.run-cache";
  static constexpr mode_t idle_mode = S_IRUSR;
  static constexpr mode_t active_mode = S_IRUSR | S_IXUSR;
  static constexpr std::uintmax_t max_bytes = 64ULL * 1024ULL * 1024ULL;
  const int parent_;
  const std::filesystem::path &active_;
  UniqueFd &live_;
  struct stat &identity_;
  const std::filesystem::path &artifact_;
  const FileDigest &digest_;
  RunCacheStatus &status_;
  const std::filesystem::path slot_;
  const std::string prefix_;
  const std::string marker_;
  UniqueFd idle_, publication_;
  RunDirectory directory_;
  struct stat idle_identity_{};
  bool warm_ = false;
  bool reserved_ = false;
  bool fresh_only_ = false;
  std::optional<FileDigest> retired_;
  std::string reason_;
  std::string error_;

  const char *version() const {
    return status_.automatic ? kManagedRunVersion : kExplicitRunVersion;
  }

  bool reject(std::string message) {
    error_ = std::move(message);
    return false;
  }

  bool io_error(std::string_view operation) {
    const int code = errno;
    return reject(std::string(operation) + ": " + std::strerror(code));
  }

  // Only before changing either file. An unavailable accelerator never
  // permits a retry, a public launch, or execution of a rejected snapshot.
  bool unavailable(std::string reason) {
    if (!status_.automatic)
      return reject(std::move(reason));
    reason_ = std::move(reason);
    fresh_only_ = true;
    return false;
  }

  bool supports_exchange() {
    struct attrlist request{};
    request.bitmapcount = ATTR_BIT_MAP_COUNT;
    request.volattr = ATTR_VOL_INFO | ATTR_VOL_CAPABILITIES;
    struct {
      std::uint32_t size;
      vol_capabilities_attr_t volume;
    } response{};
    if (::fgetattrlist(parent_, &request, &response, sizeof(response), 0) != 0)
      return io_error("read cache volume capabilities");
    constexpr auto group = VOL_CAPABILITIES_INTERFACES;
    constexpr std::uint32_t required =
      VOL_CAP_INT_RENAME_SWAP | VOL_CAP_INT_FLOCK | VOL_CAP_INT_EXTENDED_ATTR;
    if (response.size != sizeof(response) ||
        (response.volume.valid[group] & response.volume.capabilities[group] & required) != required)
      return unavailable(
        "cache volume requires atomic exchange, file locks and extended attributes");
    return true;
  }

  bool attributes(int fd, std::string_view expected) {
    errno = 0;
    acl_t acl = ::acl_get_fd_np(fd, ACL_TYPE_EXTENDED);
    if (!acl && errno != ENOENT)
      return io_error("inspect access control list");
    if (acl) {
      acl_entry_t first = nullptr;
      const int count = ::acl_get_entry(acl, ACL_FIRST_ENTRY, &first);
      if (::acl_free(acl) != 0)
        return io_error("free access control list");
      if (count != 0)
        return reject("extended access control is not allowed");
    }

    // Preserve macOS provenance. It is opaque and never authorizes execution.
    std::array<char, 512> names{};
    const ssize_t length = ::flistxattr(fd, names.data(), names.size(), XATTR_SHOWCOMPRESSION);
    if (length < 0)
      return io_error("inspect extended attributes");
    std::string_view rest(names.data(), static_cast<std::size_t>(length));
    bool seen = false;
    while (!rest.empty()) {
      const auto end = rest.find('\0');
      if (end == std::string_view::npos)
        return reject("invalid attribute list");
      const auto name = rest.substr(0, end);
      if (name == tag && !seen)
        seen = true;
      else if (name != "com.apple.provenance")
        return reject("unexpected extended attribute");
      rest.remove_prefix(end + 1);
    }
    if (seen != !expected.empty())
      return reject("missing or unexpected cache marker");
    if (!seen)
      return true;
    std::array<char, 512> buffer{};
    const auto size = ::fgetxattr(fd, tag, buffer.data(), buffer.size(), 0, 0);
    if (size < 0)
      return io_error("read cache marker");
    if (std::string_view(buffer.data(), static_cast<std::size_t>(size)) != expected)
      return reject("stale cache marker or different artifact");
    return true;
  }

  int storage() const { return status_.automatic ? directory_.get() : parent_; }

  bool bound(int fd, const std::filesystem::path &path, const struct stat &expected, mode_t mode,
             const FileDigest &image, bool tagged = true) {
    struct stat file{}, entry{};
    const int dir = path == slot_ ? storage() : parent_;
    if (::fstat(fd, &file) != 0 || ::fstatat(dir, path.c_str(), &entry, AT_SYMLINK_NOFOLLOW) != 0)
      return io_error("inspect snapshot");
    if (!S_ISREG(file.st_mode) || file.st_dev != expected.st_dev ||
        file.st_ino != expected.st_ino || file.st_dev != entry.st_dev ||
        file.st_ino != entry.st_ino || file.st_uid != ::geteuid() ||
        (file.st_mode & 07777) != mode || file.st_nlink != 1 || file.st_flags != 0 ||
        file.st_size < 0 || static_cast<std::uintmax_t>(file.st_size) != image.size)
      return reject("snapshot identity, size or permissions changed");
    if (!tagged)
      return attributes(fd, {});
    return attributes(fd, prefix_ + image.sha256);
  }

  bool contents(int fd, const FileDigest &image) {
    Sha256Digest hash;
    std::array<std::uint8_t, 65536> bytes;
    std::uintmax_t position = 0;
    while (position < image.size) {
      const auto amount = std::min<std::uintmax_t>(bytes.size(), image.size - position);
      const auto n = ::pread(fd, bytes.data(), amount, static_cast<off_t>(position));
      if (n < 0 && errno == EINTR)
        continue;
      if (n < 0)
        return io_error("read verified snapshot");
      if (n == 0)
        return reject("truncated snapshot");
      hash.update({bytes.data(), static_cast<std::size_t>(n)});
      position += static_cast<std::uintmax_t>(n);
    }
    if (hash.finish_hex() != image.sha256)
      return reject("snapshot content mismatch");
    return true;
  }

  bool make_idle(bool tagged) {
    if (!bound(live_.get(), active_, identity_, active_mode, digest_, tagged) ||
        !contents(live_.get(), digest_))
      return false;
    if (!tagged) {
      if (::fchmod(live_.get(), S_IRUSR | S_IWUSR) != 0 ||
          ::fsetxattr(live_.get(), tag, marker_.data(), marker_.size(), 0, XATTR_CREATE) != 0)
        return io_error("mark verified private copy");
    }
    if (::fchmod(live_.get(), idle_mode) != 0 || ::fsync(live_.get()) != 0)
      return io_error("seal idle copy");
    return bound(live_.get(), active_, identity_, idle_mode, digest_);
  }

  bool verified_idle(const FileDigest &image) {
    return bound(idle_.get(), slot_, idle_identity_, idle_mode, image, !reserved_) &&
           (reserved_ || contents(idle_.get(), image)) &&
           bound(idle_.get(), slot_, idle_identity_, idle_mode, image, !reserved_);
  }

  bool exchange() {
    const bool empty = reserved_;
    const FileDigest reservation{};
    const auto &prior = empty ? reservation : retired_ ? *retired_ : digest_;
    if (!verified_idle(prior) || !bound(live_.get(), active_, identity_, idle_mode, digest_))
      return false;
    if (status_.automatic && (!directory_.validate(parent_, error_) || !attributes(storage(), {})))
      return false;
    if (::renameatx_np(storage(), slot_.c_str(), parent_, active_.c_str(), RENAME_SWAP) != 0)
      return io_error("exchange private names");
    // Transfer cleanup responsibility before doing anything fallible.
    std::swap(live_, idle_);
    std::swap(identity_, idle_identity_);
    reserved_ = false;
    return bound(idle_.get(), slot_, idle_identity_, idle_mode, digest_) &&
           bound(live_.get(), active_, identity_, idle_mode, prior, !empty);
  }

  // Reserve even the first fill before any user code runs. A competitor
  // never has to guess whether an unsuccessful command had side effects.
  bool reserve() {
    idle_.reset(::openat(
      storage(), slot_.c_str(),
      O_RDONLY | O_CREAT | O_EXCL | O_EXLOCK | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW, idle_mode));
    if (!idle_.valid() && errno == EEXIST && status_.automatic)
      return unavailable("concurrent reservation");
    if (!idle_.valid())
      return io_error("reserve empty cache slot");
    reserved_ = true;
    if (::fstat(idle_.get(), &idle_identity_) != 0)
      return io_error("bind cache reservation");
    return bound(idle_.get(), slot_, idle_identity_, idle_mode, {}, false);
  }

  bool remove_reservation() noexcept {
    reserved_ = false;
    struct stat own{}, entry{};
    if (::fstat(idle_.get(), &own) != 0)
      return false;
    if (::fstatat(storage(), slot_.c_str(), &entry, AT_SYMLINK_NOFOLLOW) != 0)
      return errno == ENOENT && own.st_nlink == 0;
    if (entry.st_dev != own.st_dev || entry.st_ino != own.st_ino)
      return false;
    return ::unlinkat(storage(), slot_.c_str(), 0) == 0 && ::fstat(idle_.get(), &own) == 0 &&
           own.st_nlink == 0;
  }

  bool close_slots() {
    const bool closed = idle_.close(error_, "close run cache");
    const bool released = directory_.close(error_);
    return publication_.close(error_, "close publication guard") && released && closed;
  }

  bool private_output() {
    if (slot_.native().size() > NAME_MAX)
      return unavailable("cache name too long");
    auto policy = lock_run_publication(parent_, artifact_, digest_, publication_);
    if (policy.state == RunPublication::State::Fresh)
      return unavailable(std::move(policy.reason));
    if (policy.state == RunPublication::State::Failed)
      return reject(std::move(policy.reason));
    return attributes(parent_, {}) && attributes(publication_.get(), {});
  }

  // Only the automatic slot supports renewal. Authorize retirement of the
  // old contents independently, then verify them again at exchange. Never
  // grant them execute permission. A failed rebuild run leaves them alone.
  bool identify_previous() {
    std::array<char, 512> buffer{};
    const auto size = ::fgetxattr(idle_.get(), tag, buffer.data(), buffer.size(), 0, 0);
    if (size < 0)
      return io_error("read automatic cache marker");
    const std::string_view value(buffer.data(), static_cast<std::size_t>(size));
    if (value == marker_)
      return true;
    if (!value.starts_with(prefix_) || value.size() != marker_.size() ||
        idle_identity_.st_size <= 0 ||
        static_cast<std::uintmax_t>(idle_identity_.st_size) > max_bytes)
      return reject("unrecognized automatic cache entry");
    retired_ = FileDigest{static_cast<std::uintmax_t>(idle_identity_.st_size),
                          std::string(value.substr(prefix_.size()))};
    return verified_idle(*retired_);
  }

  bool prepare() {
    if (status_.automatic && !private_output())
      return false;
    if (digest_.size < sizeof(mach_header_64) || digest_.size > max_bytes)
      return unavailable("expected a 64-bit executable no larger than 64 MiB");
    mach_header_64 header{};
    if (::pread(live_.get(), &header, sizeof(header), 0) != sizeof(header))
      return reject("cannot read executable header");
    if (header.magic != MH_MAGIC_64 || header.filetype != MH_EXECUTE)
      return unavailable("expected a thin 64-bit Mach-O executable");
    if (!supports_exchange())
      return false;
    if (::flock(live_.get(), LOCK_EX | LOCK_NB) != 0)
      return io_error("lock private copy");
    if (!bound(live_.get(), active_, identity_, active_mode, digest_, false))
      return false;
    if (status_.automatic && (!directory_.acquire(parent_, error_) || !attributes(storage(), {})))
      return false;
    if (::fstatat(storage(), slot_.c_str(), &idle_identity_, AT_SYMLINK_NOFOLLOW) != 0) {
      if (errno == ENOENT)
        return reserve();
      return io_error("inspect cache path");
    }
    if (!S_ISREG(idle_identity_.st_mode))
      return reject("cache path is not a regular file");
    idle_.reset(::openat(storage(), slot_.c_str(), O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW));
    if (!idle_.valid())
      return io_error("open cache slot");
    if (::flock(idle_.get(), LOCK_EX | LOCK_NB) != 0) {
      if (status_.automatic && errno == EWOULDBLOCK)
        return unavailable("busy slot");
      return io_error("lock cache slot");
    }
    if (status_.automatic) {
      if (!identify_previous())
        return false;
      if (retired_)
        return true;
    }
    if (!make_idle(false) || !exchange())
      return false;
    if (::fchmod(live_.get(), active_mode) != 0)
      return io_error("activate validated copy");
    warm_ = true;
    return bound(live_.get(), active_, identity_, active_mode, digest_) &&
           contents(live_.get(), digest_) &&
           bound(live_.get(), active_, identity_, active_mode, digest_);
  }

  bool retain() { return make_idle(warm_) && exchange(); }
};

} // namespace nebula::cli::lease_detail
