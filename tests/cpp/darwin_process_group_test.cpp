#include "cli/darwin_process_group.hpp"

#include <array>
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <future>
#include <iostream>
#include <string>
#include <thread>

#include <sys/wait.h>
#include <unistd.h>

namespace {
using namespace std::chrono_literals;
using nebula::cli::darwin::classify_group;
using nebula::cli::darwin::confirm_group_exit;
using nebula::cli::darwin::GroupState;
using nebula::cli::darwin::observe_group;
using Clock = std::chrono::steady_clock;

bool check_snapshots() {
  std::string detail;
  std::array<kinfo_proc, 2> records{};
  for (auto &member : records) {
    member.kp_eproc.e_pgid = 101;
    member.kp_proc.p_stat = SZOMB;
  }
  records[0].kp_proc.p_pid = 102;
  records[1].kp_proc.p_pid = 101;
  const auto classify = [&] { return classify_group(records, 101, 101, detail); };
  if (classify() != GroupState::OnlyZombies)
    return false;
  records[0].kp_proc.p_stat = SRUN;
  if (classify() != GroupState::LiveMembers)
    return false;
  records[1].kp_proc.p_pid = 103;
  if (classify() != GroupState::Unavailable)
    return false;
  records[1].kp_proc.p_pid = 101;
  records[1].kp_proc.p_stat = SRUN;
  if (classify() != GroupState::LiveLeader)
    return false;
  records[1].kp_proc.p_stat = SZOMB;
  records[0].kp_proc.p_pid = 101;
  if (classify() != GroupState::Unavailable)
    return false;
  records[0].kp_proc.p_pid = 102;
  records[0].kp_eproc.e_pgid = 103;
  return classify() == GroupState::Unavailable;
}

// Children exit cooperatively. Keep both wait statuses until the observations
// finish so the test checks the real kernel snapshot and the retained leader.
class Child {
public:
  Child() = default;
  Child(const Child &) = delete;
  Child &operator=(const Child &) = delete;

  bool start(pid_t group, int other_writer = -1) {
    int pipe_fds[2];
    if (::pipe(pipe_fds) != 0)
      return false;
    pid_ = ::fork();
    if (pid_ == 0) {
      if (other_writer >= 0)
        ::close(other_writer);
      ::close(pipe_fds[1]);
      char byte = 0;
      ssize_t count;
      do {
        count = ::read(pipe_fds[0], &byte, 1);
      } while (count < 0 && errno == EINTR);
      ::_exit(count == 0 ? 0 : 1);
    }
    ::close(pipe_fds[0]);
    writer_ = pipe_fds[1];
    return pid_ > 0 && ::setpgid(pid_, group) == 0;
  }
  pid_t pid() const { return pid_; }
  int writer() const { return writer_; }
  void finish() {
    if (writer_ >= 0) {
      ::close(writer_);
      writer_ = -1;
    }
  }
  bool exited() const {
    siginfo_t info{};
    int rc;
    do {
      rc = ::waitid(P_PID, static_cast<id_t>(pid_), &info, WEXITED | WNOWAIT);
    } while (rc < 0 && errno == EINTR);
    return rc == 0 && info.si_pid == pid_ && info.si_code == CLD_EXITED && info.si_status == 0;
  }
  ~Child() {
    finish();
    if (pid_ > 0) {
      int status;
      while (::waitpid(pid_, &status, 0) < 0 && errno == EINTR) {
      }
    }
  }

private:
  pid_t pid_ = -1;
  int writer_ = -1;
};

bool check_real_group() {
  Child leader;
  Child member;
  if (!leader.start(0) || !member.start(leader.pid(), leader.writer()))
    return false;
  const auto group = leader.pid();
  std::string detail;
  if (observe_group(group, group, detail) != GroupState::LiveLeader)
    return false;
  if (confirm_group_exit(group, true, Clock::now() + 1s, 1ms, detail) ||
      detail.find("deadline") != std::string::npos)
    return false;
  leader.finish();
  if (!leader.exited() || observe_group(group, group, detail) != GroupState::LiveMembers)
    return false;
  if (confirm_group_exit(group, true, Clock::now() + 25ms, 2ms, detail) ||
      detail.find("deadline") == std::string::npos)
    return false;
  // The failed audit must not consume either status or stop the live member.
  if (!leader.exited() || observe_group(group, group, detail) != GroupState::LiveMembers)
    return false;
  auto release = std::async(std::launch::async, [&member] {
    std::this_thread::sleep_for(35ms);
    member.finish();
  });
  const bool confirmed = confirm_group_exit(group, true, Clock::now() + 2s, 2ms, detail);
  release.get();
  return confirmed && detail.empty() && leader.exited() && member.exited();
}

bool check_pending_exit() {
  Child leader;
  if (!leader.start(0))
    return false;
  const auto group = leader.pid();
  std::string detail;
  if (confirm_group_exit(group, false, Clock::now() + 25ms, 2ms, detail) ||
      detail.find("deadline") == std::string::npos ||
      observe_group(group, group, detail) != GroupState::LiveLeader)
    return false;
  auto release = std::async(std::launch::async, [&leader] {
    std::this_thread::sleep_for(35ms);
    leader.finish();
  });
  const bool confirmed = confirm_group_exit(group, false, Clock::now() + 2s, 2ms, detail);
  release.get();
  return confirmed && detail.empty() && leader.exited();
}
} // namespace

int main() {
  if (!check_snapshots() || !check_real_group() || !check_pending_exit()) {
    std::cerr << "Darwin group observation did not preserve the leader and its members\n";
    return EXIT_FAILURE;
  }
  std::cout << "darwin-group-observation-ok\n";
  return EXIT_SUCCESS;
}
