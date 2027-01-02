#pragma once

#include "cli/cli_shared.hpp"

#include <string>
#include <string_view>

inline bool parse_run_gate(std::string_view s, RunGate &out) {
  if (s == "high") {
    out = RunGate::High;
    return true;
  }
  if (s == "all") {
    out = RunGate::All;
    return true;
  }
  if (s == "none") {
    out = RunGate::None;
    return true;
  }
  return false;
}

inline bool parse_preflight_mode(std::string_view s, PreflightMode &out) {
  if (s == "fast") {
    out = PreflightMode::Fast;
    return true;
  }
  if (s == "off") {
    out = PreflightMode::Off;
    return true;
  }
  return false;
}

inline bool select_run_cache(std::string_view flag, CliOptions &opt, std::string &err) {
  const auto mode = flag == "--run-cache" ? RunCacheMode::Required : RunCacheMode::Disabled;
  if (opt.run_cache != RunCacheMode::Automatic) {
    err = opt.run_cache == mode ? "duplicate option: " + std::string(flag)
                                : "--run-cache conflicts with --no-run-cache";
    return false;
  }
  opt.run_cache = mode;
  return true;
}

inline bool validate_run_cache(const CliOptions &opt, std::string &err) {
  if (opt.run_cache != RunCacheMode::Required)
    return true;
  if (!opt.no_build || opt.run_timeout_ms <= 0 || opt.reuse) {
    err = "--run-cache requires --no-build and --run-timeout-ms without --reuse";
    return false;
  }
#if !defined(__APPLE__)
  err = "--run-cache is only supported on macOS";
  return false;
#else
  return true;
#endif
}
