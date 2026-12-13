#pragma once

#if defined(__APPLE__)

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstddef>
#include <cstring>
#include <span>
#include <string>
#include <thread>
#include <vector>

#include <sys/sysctl.h>
#include <sys/types.h>

namespace nebula::cli::darwin {

enum class GroupState { OnlyZombies, LiveLeader, LiveMembers, Unavailable };

inline GroupState classify_group(std::span<const kinfo_proc> processes, pid_t group, pid_t leader,
                                 std::string &detail) {
  bool found_leader = false;
  bool live_leader = false;
  bool live_member = false;
  for (const auto &process : processes) {
    if (process.kp_eproc.e_pgid != group || process.kp_proc.p_pid <= 0) {
      detail = "Darwin process-group audit returned a mismatched identity";
      return GroupState::Unavailable;
    }
    if (process.kp_proc.p_pid == leader) {
      if (found_leader) {
        detail = "Darwin process-group audit returned a duplicate leader";
        return GroupState::Unavailable;
      }
      found_leader = true;
      live_leader = process.kp_proc.p_stat != SZOMB;
    } else if (process.kp_proc.p_stat != SZOMB) {
      live_member = true;
    }
  }
  if (!found_leader) {
    detail = "Darwin process-group audit did not retain the expected zombie leader";
    return GroupState::Unavailable;
  }
  if (live_leader || live_member) {
    detail = "Darwin process group still contains a live process";
    return live_leader ? GroupState::LiveLeader : GroupState::LiveMembers;
  }
  detail.clear();
  return GroupState::OnlyZombies;
}

inline GroupState observe_group(pid_t process_group, pid_t expected_leader, std::string &detail) {
  if (process_group <= 0 || expected_leader <= 0) {
    detail = "Darwin process-group audit requires positive process identifiers";
    return GroupState::Unavailable;
  }
  constexpr std::size_t kMaxProcessGroupMembers = 4096U;
  constexpr std::size_t kMaxSnapshotAttempts = 3U;
  int mib[4] = {CTL_KERN, KERN_PROC, KERN_PROC_PGRP, static_cast<int>(process_group)};
  for (std::size_t attempt = 0; attempt < kMaxSnapshotAttempts; ++attempt) {
    std::size_t requested_bytes = 0U;
    if (::sysctl(mib, 4U, nullptr, &requested_bytes, nullptr, 0U) != 0) {
      detail = "Darwin process-group audit size query failed: " + std::string(std::strerror(errno));
      return GroupState::Unavailable;
    }
    if (requested_bytes == 0U) {
      detail = "Darwin process-group audit returned an empty snapshot";
      return GroupState::Unavailable;
    }
    constexpr std::size_t kMaxSnapshotBytes = kMaxProcessGroupMembers * sizeof(kinfo_proc);
    if (requested_bytes > kMaxSnapshotBytes) {
      detail = "Darwin process-group audit exceeded its 4096-member bound";
      return GroupState::Unavailable;
    }
    const std::size_t requested_records =
      requested_bytes / sizeof(kinfo_proc) + (requested_bytes % sizeof(kinfo_proc) == 0U ? 0U : 1U);
    const std::size_t capacity = std::min(kMaxProcessGroupMembers, requested_records + 16U);
    std::vector<kinfo_proc> processes(capacity);
    std::size_t snapshot_bytes = processes.size() * sizeof(kinfo_proc);
    if (::sysctl(mib, 4U, processes.data(), &snapshot_bytes, nullptr, 0U) != 0) {
      const int snapshot_error = errno;
      if (snapshot_error == ENOMEM && attempt + 1U < kMaxSnapshotAttempts)
        continue;
      detail = "Darwin process-group audit failed: " + std::string(std::strerror(snapshot_error));
      return GroupState::Unavailable;
    }
    if (snapshot_bytes == 0U || snapshot_bytes > processes.size() * sizeof(kinfo_proc) ||
        snapshot_bytes % sizeof(kinfo_proc) != 0U) {
      detail = "Darwin process-group audit returned a malformed snapshot";
      return GroupState::Unavailable;
    }
    return classify_group({processes.data(), snapshot_bytes / sizeof(kinfo_proc)}, process_group,
                          expected_leader, detail);
  }
  detail = "Darwin process-group audit could not obtain a stable bounded snapshot";
  return GroupState::Unavailable;
}

// Darwin may return EPERM as a group is exiting, before waitid reports the
// leader's status. The sole waiter retains the unreaped leader throughout.
// Require its presence in every snapshot, never let an observed exit reverse,
// and never consume the wait status or send a second signal here.
inline bool confirm_group_exit(pid_t leader, bool leader_exited,
                               std::chrono::steady_clock::time_point deadline,
                               std::chrono::milliseconds interval, std::string &detail) {
  for (;;) {
    const auto state = observe_group(leader, leader, detail);
    if (state == GroupState::OnlyZombies)
      return true;
    if (state == GroupState::Unavailable || (leader_exited && state == GroupState::LiveLeader))
      return false;
    if (state == GroupState::LiveMembers)
      leader_exited = true;
    const auto now = std::chrono::steady_clock::now();
    if (now >= deadline) {
      detail = "Darwin process group still contains a live member at the cleanup deadline";
      return false;
    }
    std::this_thread::sleep_until(std::min(deadline, now + interval));
  }
}

} // namespace nebula::cli::darwin

#endif
