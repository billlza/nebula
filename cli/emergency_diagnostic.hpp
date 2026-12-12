#pragma once

#if !defined(_WIN32)
#include <cerrno>
#include <cstddef>
#include <unistd.h>

namespace nebula::cli {

// Best-effort diagnostics in cleanup paths must not throw, allocate or clobber
// the original errno. Only retry an interrupted write, with a finite budget.
inline void write_emergency_diagnostic(const char *message, std::size_t size) noexcept {
  const int original_error = errno;
  unsigned interruptions = 0;
  while (size != 0) {
    const ssize_t written = ::write(STDERR_FILENO, message, size);
    if (written > 0) {
      message += written;
      size -= static_cast<std::size_t>(written);
    } else if (written < 0 && errno == EINTR && interruptions < 8) {
      ++interruptions;
    } else {
      break;
    }
  }
  errno = original_error;
}

template <std::size_t N>
[[noreturn]] void fatal_cleanup(const char (&message)[N]) noexcept {
  write_emergency_diagnostic(message, N - 1);
  ::_exit(125);
}

} // namespace nebula::cli
#endif
