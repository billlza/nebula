#pragma once

#include <string_view>

namespace nebula::cli {

// Preserve the build-key spelling. Native source selectors also accept the
// aliases used by the supported 64-bit toolchains.
inline constexpr std::string_view kHostArchitectureName =
#if defined(__x86_64__) || defined(_M_X64)
  "x86_64";
#elif defined(__aarch64__) || defined(__arm64__) || defined(_M_ARM64)
  "aarch64";
#elif defined(__i386__) || defined(_M_IX86)
  "x86";
#else
  "unknown-arch";
#endif

[[nodiscard]] constexpr std::string_view native_architecture(std::string_view name) noexcept {
  if (name == "x86_64" || name == "amd64")
    return "x86_64";
  if (name == "arm64" || name == "aarch64")
    return "arm64";
  return {};
}

inline constexpr auto kNativeHostArchitecture = native_architecture(kHostArchitectureName);

[[nodiscard]] constexpr bool matches_native_host(std::string_view selector) noexcept {
  return !kNativeHostArchitecture.empty() &&
         native_architecture(selector) == kNativeHostArchitecture;
}

} // namespace nebula::cli
