#pragma once

#include <cstdint>

enum class BuildMode : std::uint8_t {
  Debug,
  Release,
};

enum class NativeSourceLanguage : std::uint8_t { C, Cxx, Asm };
