#pragma once

#include "nir/ir.hpp"

#include <array>
#include <cstdint>
#include <initializer_list>
#include <string>
#include <vector>

namespace nebula::codegen::x86_64 {

struct Rejection {
  std::string reason;
};

using Byte = std::uint8_t;
using Bytes = std::vector<Byte>;
inline constexpr std::size_t max_section = 16U * 1024U * 1024U;

// Use the architectural register numbers in the ModR/M reg field.
enum class Reg : Byte { ax = 0, cx = 1, dx = 2, si = 6, di = 7, r8 = 8, r9 = 9 };
inline constexpr std::array arguments{Reg::di, Reg::si, Reg::dx, Reg::cx, Reg::r8, Reg::r9};
enum class Cond : Byte {
  overflow = 0,
  equal = 4,
  different = 5,
  above = 7,
  less = 12,
  at_least = 13,
  at_most = 14,
  greater = 15
};

inline void little(Bytes &out, std::uint64_t value, unsigned width) {
  for (unsigned i = 0; i < width; ++i) {
    out.push_back(static_cast<Byte>(value));
    value >>= 8;
  }
}

// Fixed encodings for the integer NIR subset. All temporaries are frame
// slots, so the stack pointer stays aligned even inside nested calls.
class Code {
public:
  Bytes bytes;
  std::size_t here() const { return bytes.size(); }

  void emit(std::initializer_list<Byte> instruction) {
    if (instruction.size() > max_section - here())
      throw Rejection{"native text exceeds 16 MiB"};
    bytes.insert(bytes.end(), instruction);
  }

  std::size_t word(std::uint32_t value = 0) {
    if (here() > max_section - 4)
      throw Rejection{"native text exceeds 16 MiB"};
    const auto offset = here();
    little(bytes, value, 4);
    return offset;
  }

  void patch(std::size_t offset, std::uint32_t value) {
    for (unsigned i = 0; i < 4; ++i)
      bytes.at(offset + i) = static_cast<Byte>(value >> (8U * i));
  }

  void link(std::size_t offset, std::size_t target) {
    // Both offsets belong to the same bounded text section. Negative
    // displacements are encoded modulo 2^32, relative to the following RIP.
    if (target > here() || offset + 4 > here())
      throw Rejection{"invalid branch target"};
    patch(offset, static_cast<std::uint32_t>(target) - static_cast<std::uint32_t>(offset + 4));
  }

  std::size_t jump() {
    emit({0xe9});
    return word();
  }
  std::size_t jump_if(Cond c) {
    emit({0x0f, static_cast<Byte>(0x80 | static_cast<Byte>(c))});
    return word();
  }

  void trap_if(Cond c) {
    // Invert the condition to skip the two-byte UD2 on success.
    emit({static_cast<Byte>(0x70 | (static_cast<Byte>(c) ^ 1U)), 2, 0x0f, 0x0b});
  }
  void test() { emit({0x48, 0x85, 0xc0}); } // test rax, rax
  void constant(std::int64_t value) {
    if (value >= 0 && value <= 0xffffffffLL) {
      emit({0xb8}); // mov eax, imm32 zero-extends to rax
      word(static_cast<std::uint32_t>(value));
      return;
    }
    emit({0x48, 0xb8});
    if (here() > max_section - 8)
      throw Rejection{"native text exceeds 16 MiB"};
    little(bytes, static_cast<std::uint64_t>(value), 8);
  }

  void frame_access(Byte op, std::uint32_t slot, Reg reg) {
    const auto r = static_cast<Byte>(reg);
    const auto rex = static_cast<Byte>(r >= 8 ? 0x4c : 0x48);
    const auto disp = 0U - 8U * (slot + 1);
    const auto modrm = static_cast<Byte>((slot < 16 ? 0x45 : 0x85) | ((r & 7) << 3));
    emit({rex, op, modrm});
    if (slot < 16)
      emit({static_cast<Byte>(disp)});
    else
      word(disp);
  }
  void load(std::uint32_t slot, Reg reg = Reg::ax) { frame_access(0x8b, slot, reg); }
  void save(std::uint32_t slot, Reg reg = Reg::ax) { frame_access(0x89, slot, reg); }
  void boolean(Cond c) {
    emit({0x0f, static_cast<Byte>(0x90 | static_cast<Byte>(c)), 0xc0, 0x0f, 0xb6, 0xc0});
  }

  // Input: lhs in RAX, rhs in RCX. All arithmetic faults use the same
  // invalid-opcode trap as the freestanding bootstrap path.
  void binary(nir::BinOp op) {
    using B = nir::BinOp;
    switch (op) {
    case B::Add:
      emit({0x48, 0x01, 0xc8});
      break;
    case B::Sub:
      emit({0x48, 0x29, 0xc8});
      break;
    case B::Mul:
      emit({0x48, 0x0f, 0xaf, 0xc1});
      break;
    case B::Div:
    case B::Mod: {
      emit({0x48, 0x85, 0xc9}); // test rcx, rcx
      trap_if(Cond::equal);
      emit({0x48, 0x83, 0xf9, 0xff}); // cmp rcx, -1
      const auto normal = jump_if(Cond::different);
      emit({0x48, 0xba}); // movabs rdx, INT64_MIN
      word(0);
      word(0x80000000);
      emit({0x48, 0x39, 0xd0}); // cmp rax, rdx
      trap_if(Cond::equal);
      link(normal, here());
      emit({0x48, 0x99, 0x48, 0xf7, 0xf9}); // cqo, idiv rcx
      if (op == B::Mod)
        emit({0x48, 0x89, 0xd0});
      return;
    }
    default:
      emit({0x48, 0x39, 0xc8}); // cmp rax, rcx
      switch (op) {
      case B::Eq:
        return boolean(Cond::equal);
      case B::Ne:
        return boolean(Cond::different);
      case B::Lt:
        return boolean(Cond::less);
      case B::Lte:
        return boolean(Cond::at_most);
      case B::Gt:
        return boolean(Cond::greater);
      case B::Gte:
        return boolean(Cond::at_least);
      default:
        throw Rejection{"unsupported binary instruction"};
      }
    }
    trap_if(Cond::overflow);
  }
};

} // namespace nebula::codegen::x86_64
