#pragma once

#include "cli/project.hpp"

#include <cctype>
#include <stdexcept>
#include <string>
#include <string_view>

inline std::string sanitize_artifact_stem(std::string_view text) {
  std::string out;
  out.reserve(text.size());
  for (char ch : text) {
    if (std::isalnum(static_cast<unsigned char>(ch)) || ch == '_' || ch == '-') {
      out.push_back(ch);
    } else {
      out.push_back('_');
    }
  }
  return out.empty() ? std::string("nebula_artifact") : out;
}

inline std::string default_header_stem(const LoadedCompileInput &loaded,
                                       const fs::path &effective_file) {
  const std::string base =
    !loaded.project_name.empty() ? loaded.project_name : effective_file.stem().string();
  return sanitize_artifact_stem(base);
}

inline fs::path default_build_artifact_path(const LoadedCompileInput &loaded,
                                            const fs::path &effective_file, const CliOptions &opt) {
  if (opt.out_path.has_value())
    return *opt.out_path;
  const std::string stem = default_header_stem(loaded, effective_file);
  switch (opt.artifact_kind) {
  case BuildArtifactKind::Executable:
    return opt.out_dir / (effective_file.stem().string() + ".out");
  case BuildArtifactKind::StaticLib:
    return opt.out_dir / ("lib" + stem + ".a");
  case BuildArtifactKind::SharedLib:
#if defined(_WIN32)
    return opt.out_dir / (stem + ".dll");
#elif defined(__APPLE__)
    return opt.out_dir / ("lib" + stem + ".dylib");
#else
    return opt.out_dir / ("lib" + stem + ".so");
#endif
  case BuildArtifactKind::Wasm:
    return opt.out_dir / (stem + ".wasm");
  case BuildArtifactKind::NativeObject:
    return opt.out_dir / (effective_file.stem().string() + ".native.o");
  case BuildArtifactKind::FreestandingObject:
    return opt.out_dir / (effective_file.stem().string() + ".o");
  }
  throw std::logic_error("invalid build artifact kind");
}

inline fs::path header_output_path_for(const LoadedCompileInput &loaded,
                                       const fs::path &effective_file,
                                       const fs::path &artifact_path) {
  return artifact_path.parent_path() / (default_header_stem(loaded, effective_file) + ".h");
}
