#pragma once

#include "frontend/source.hpp"

#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string_view>

namespace nebula::cli::lsp {

struct Utf8Scalar {
  std::uint32_t codepoint = 0;
  std::size_t byte_length = 1;
};

inline int utf16_units_for_codepoint(std::uint32_t codepoint) {
  return codepoint > 0xFFFF ? 2 : 1;
}

inline Utf8Scalar decode_utf8_scalar(std::string_view text, std::size_t offset) {
  const auto continuation = [&](std::size_t index) {
    return index < text.size() &&
           (static_cast<unsigned char>(text[index]) & 0xC0u) == 0x80u;
  };

  const unsigned char lead = static_cast<unsigned char>(text[offset]);
  if (lead < 0x80u) return {lead, 1};
  if ((lead & 0xE0u) == 0xC0u && continuation(offset + 1)) {
    const std::uint32_t codepoint =
        (static_cast<std::uint32_t>(lead & 0x1Fu) << 6) |
        static_cast<std::uint32_t>(static_cast<unsigned char>(text[offset + 1]) & 0x3Fu);
    if (codepoint >= 0x80u) return {codepoint, 2};
  }
  if ((lead & 0xF0u) == 0xE0u && continuation(offset + 1) && continuation(offset + 2)) {
    const std::uint32_t codepoint =
        (static_cast<std::uint32_t>(lead & 0x0Fu) << 12) |
        (static_cast<std::uint32_t>(static_cast<unsigned char>(text[offset + 1]) & 0x3Fu) << 6) |
        static_cast<std::uint32_t>(static_cast<unsigned char>(text[offset + 2]) & 0x3Fu);
    if (codepoint >= 0x800u && !(codepoint >= 0xD800u && codepoint <= 0xDFFFu)) {
      return {codepoint, 3};
    }
  }
  if ((lead & 0xF8u) == 0xF0u && continuation(offset + 1) && continuation(offset + 2) &&
      continuation(offset + 3)) {
    const std::uint32_t codepoint =
        (static_cast<std::uint32_t>(lead & 0x07u) << 18) |
        (static_cast<std::uint32_t>(static_cast<unsigned char>(text[offset + 1]) & 0x3Fu) << 12) |
        (static_cast<std::uint32_t>(static_cast<unsigned char>(text[offset + 2]) & 0x3Fu) << 6) |
        static_cast<std::uint32_t>(static_cast<unsigned char>(text[offset + 3]) & 0x3Fu);
    if (codepoint >= 0x10000u && codepoint <= 0x10FFFFu) return {codepoint, 4};
  }
  return {lead, 1};
}

// Only pass positions from this buffer's lexer, in token order. Advancing
// once avoids rescanning every preceding line for each UTF-16 coordinate.
class Utf16Columns {
public:
  explicit Utf16Columns(std::string_view text) : text_(text) {}

  int advance_to(const nebula::frontend::SourcePos& position) {
    if (position.offset < byte_ || position.offset > text_.size())
      throw std::logic_error("source position is outside the ordered lexer stream");
    while (byte_ < position.offset) {
      if (text_[byte_] == '\n') {
        ++byte_;
        units_ = 0;
        line_ended_ = false;
      } else if (line_ended_ || text_[byte_] == '\r') {
        ++byte_;
        line_ended_ = true;
      } else {
        const auto scalar = decode_utf8_scalar(text_, byte_);
        units_ += utf16_units_for_codepoint(scalar.codepoint);
        byte_ += scalar.byte_length;
      }
    }
    return units_;
  }

private:
  std::string_view text_;
  std::size_t byte_ = 0;
  int units_ = 0;
  bool line_ended_ = false;
};

} // namespace nebula::cli::lsp
