#pragma once

#include <charconv>
#include <cmath>
#include <string>
#include <system_error>

#if defined(__APPLE__)
#include <cerrno>
#include <xlocale.h>
#endif

namespace nebula::frontend {

// Convert one complete decimal token without consulting the process locale.
// Callers own the grammar (for example, JSON disallows a leading '+').
inline std::errc parse_decimal(const std::string& token, double& value) {
  if (token.empty() || token.find_first_not_of("0123456789eE+-.") != std::string::npos) {
    return std::errc::invalid_argument;
  }
  const char* last = token.data() + token.size();
#if defined(__APPLE__)
  // Floating-point from_chars is unavailable on macOS 15. Darwin provides
  // an explicit C locale without allocating or changing the thread locale.
  char* end = nullptr;
  const int saved_errno = errno;
  errno = 0;
  const double parsed = ::strtod_l(token.c_str(), &end, LC_C_LOCALE);
  const int error = errno;
  errno = saved_errno;
  if (end != last) return std::errc::invalid_argument;
  // ERANGE alone also covers a nonzero, representable subnormal.
  if (error == ERANGE && parsed == 0.0) return std::errc::result_out_of_range;
#else
  const char* first = token.data();
  if (*first == '+') {
    ++first;
    if (first == last || *first == '-') return std::errc::invalid_argument;
  }
  double parsed = 0.0;
  const auto [end, error] = std::from_chars(first, last, parsed, std::chars_format::general);
  if (end != last) return std::errc::invalid_argument;
  if (error != std::errc{}) return error;
#endif
  if (!std::isfinite(parsed)) return std::errc::result_out_of_range;
  value = parsed;
  return {};
}

} // namespace nebula::frontend
