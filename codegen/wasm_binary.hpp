#pragma once

#include "frontend/source.hpp"

#include <bit>
#include <cstdint>
#include <limits>
#include <string>
#include <string_view>
#include <utility>

namespace nebula::codegen::wasm {

// WebAssembly Core 1 binary format. The output has no linear memory or imports.
enum class Type : std::uint8_t { Void = 0x40, I32 = 0x7f, I64 = 0x7e, F64 = 0x7c };
enum class Op : std::uint8_t {
  Trap = 0x00,
  Block = 0x02,
  Loop = 0x03,
  If = 0x04,
  Else = 0x05,
  End = 0x0b,
  Br = 0x0c,
  BrIf = 0x0d,
  Return = 0x0f,
  Call = 0x10,
  Drop = 0x1a,
  Get = 0x20,
  Set = 0x21,
  I32Const = 0x41,
  I64Const = 0x42,
  F64Const = 0x44,
  Eqz = 0x45,
  Eq = 0x46,
  Ne = 0x47,
  GtU = 0x4b,
  I64Eqz = 0x50,
  I64Eq = 0x51,
  I64Ne = 0x52,
  I64Lt = 0x53,
  I64Gt = 0x55,
  I64Le = 0x57,
  I64Ge = 0x59,
  F64Eq = 0x61,
  F64Ne = 0x62,
  F64Lt = 0x63,
  F64Gt = 0x64,
  F64Le = 0x65,
  F64Ge = 0x66,
  And = 0x71,
  Add = 0x7c,
  Sub = 0x7d,
  Mul = 0x7e,
  Div = 0x7f,
  Rem = 0x81,
  I64And = 0x83,
  I64Xor = 0x85,
  F64Add = 0xa0,
  F64Sub = 0xa1,
  F64Mul = 0xa2,
  F64Div = 0xa3
};

struct Rejection {
  frontend::Span span;
  std::string message;
};

inline constexpr std::size_t max_bytes = 16 * 1024 * 1024;
inline constexpr std::string_view header{"\0asm\1\0\0\0", 8};

class Writer {
  std::string data_;

  void reserve_space(std::size_t n) const {
    if (n > max_bytes - data_.size())
      throw Rejection{{}, "module exceeds 16 MiB"};
  }

public:
  const std::string &data() const { return data_; }
  std::string finish() && { return std::move(data_); }
  void byte(std::uint8_t value) {
    reserve_space(1);
    data_.push_back(static_cast<char>(value));
  }
  void append(std::string_view bytes) {
    reserve_space(bytes.size());
    data_.append(bytes);
  }
  void type(Type value) { byte(static_cast<std::uint8_t>(value)); }
  void op(Op instruction) { byte(static_cast<std::uint8_t>(instruction)); }
  void count(std::size_t n) {
    if (n > std::numeric_limits<std::uint32_t>::max())
      throw Rejection{{}, "index exceeds u32"};
    do {
      auto low = static_cast<std::uint8_t>(n & 0x7f);
      n >>= 7;
      byte(static_cast<std::uint8_t>(low | (n ? 0x80 : 0)));
    } while (n);
  }
  void sized(std::string_view bytes) {
    count(bytes.size());
    append(bytes);
  }
  void section(std::uint8_t id, const Writer &body) {
    byte(id);
    sized(body.data());
  }
  void indexed(Op instruction, std::size_t id) {
    op(instruction);
    count(id);
  }
  void begin(Op instruction, Type result = Type::Void) {
    op(instruction);
    type(result);
  }
  void boolean(bool b) {
    op(Op::I32Const);
    byte(b ? 1 : 0);
  }
  void integer(std::int64_t n) {
    op(Op::I64Const);
    // The high bit of the last seven-bit group carries the sign.
    for (;;) {
      const auto low = static_cast<std::uint8_t>(n & 0x7f);
      n >>= 7;
      if ((n == 0 && low < 64) || (n == -1 && low >= 64)) {
        byte(low);
        return;
      }
      byte(static_cast<std::uint8_t>(low | 0x80));
    }
  }
  void floating(double value) {
    static_assert(std::numeric_limits<double>::is_iec559);
    op(Op::F64Const);
    const auto bits = std::bit_cast<std::uint64_t>(value);
    for (int shift = 0; shift < 64; shift += 8)
      byte(static_cast<std::uint8_t>(bits >> shift));
  }
  void trap_if() {
    begin(Op::If);
    op(Op::Trap);
    op(Op::End);
  }
};

} // namespace nebula::codegen::wasm
