#pragma once

#include <cstdint>
#include <initializer_list>
#include <stdexcept>
#include <string_view>

enum class BuildMode : std::uint8_t {
  Debug,
  Release,
};

enum class NativeSourceLanguage : std::uint8_t { C, Cxx, Asm };

enum class BuildArtifactKind : std::uint8_t {
  Executable,
  StaticLib,
  SharedLib,
  FreestandingObject,
  Wasm,
  NativeObject,
};

inline bool is_standalone_artifact(BuildArtifactKind kind) {
  return kind == BuildArtifactKind::NativeObject || kind == BuildArtifactKind::Wasm;
}

inline const char *artifact_kind_name(BuildArtifactKind kind) {
  switch (kind) {
  case BuildArtifactKind::Executable: return "executable";
  case BuildArtifactKind::StaticLib: return "staticlib";
  case BuildArtifactKind::SharedLib: return "sharedlib";
  case BuildArtifactKind::FreestandingObject: return "freestanding-object";
  case BuildArtifactKind::Wasm: return "wasm";
  case BuildArtifactKind::NativeObject: return "native-object";
  }
  throw std::logic_error("invalid build artifact kind");
}

inline bool parse_build_artifact_kind(std::string_view name, BuildArtifactKind &out) {
  if (name == "exe") name = "executable";
  for (auto kind : {BuildArtifactKind::Executable, BuildArtifactKind::StaticLib,
                    BuildArtifactKind::SharedLib, BuildArtifactKind::FreestandingObject,
                    BuildArtifactKind::Wasm, BuildArtifactKind::NativeObject}) {
    if (name == artifact_kind_name(kind)) {
      out = kind;
      return true;
    }
  }
  return false;
}
