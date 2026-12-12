#pragma once

#include <cstddef>
#include <cstdint>
#include <string_view>

namespace nebula::experimental::input_hosted {

[[nodiscard]] constexpr bool valid_utf8(std::string_view text) noexcept {
  std::size_t index = 0;
  while (index < text.size()) {
    const auto lead = static_cast<unsigned char>(text[index]);
    std::size_t continuation_count = 0;
    std::uint32_t codepoint = 0;
    if (lead <= 0x7FU) {
      ++index;
      continue;
    }
    if ((lead & 0xE0U) == 0xC0U) {
      continuation_count = 1;
      codepoint = lead & 0x1FU;
    } else if ((lead & 0xF0U) == 0xE0U) {
      continuation_count = 2;
      codepoint = lead & 0x0FU;
    } else if ((lead & 0xF8U) == 0xF0U) {
      continuation_count = 3;
      codepoint = lead & 0x07U;
    } else {
      return false;
    }
    if (index + continuation_count >= text.size()) {
      return false;
    }
    for (std::size_t offset = 1; offset <= continuation_count; ++offset) {
      const auto next = static_cast<unsigned char>(text[index + offset]);
      if ((next & 0xC0U) != 0x80U) {
        return false;
      }
      codepoint = (codepoint << 6U) | (next & 0x3FU);
    }
    const bool overlong = (continuation_count == 1 && codepoint < 0x80U) ||
                          (continuation_count == 2 && codepoint < 0x800U) ||
                          (continuation_count == 3 && codepoint < 0x10000U);
    if (overlong || codepoint > 0x10FFFFU || (codepoint >= 0xD800U && codepoint <= 0xDFFFU)) {
      return false;
    }
    index += continuation_count + 1;
  }
  return true;
}

} // namespace nebula::experimental::input_hosted
