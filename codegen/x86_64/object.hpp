#pragma once

#include "codegen/x86_64/encoding.hpp"

#include <string_view>

namespace nebula::codegen::x86_64 {

// System V AMD64 ET_REL. Direct calls are fixed up inside .text. Only
// RIP-relative references to the separate read-only literal pool relocate.
struct Object {
  Code text;
  Bytes constants;
  Bytes relocations;
  Bytes symbols = Bytes(24, 0); // STN_UNDEF
  Bytes strings{0};

  enum Section : unsigned { Null, Text, ReadOnly, RelaText, Symtab, Strtab, Names, Stack, Count };

  Object() {
    // Local section symbol #1 is the base of each R_X86_64_PC32 relocation.
    symbol({}, 3, ReadOnly, 0, 0);
  }

  static std::size_t name(Bytes &table, std::string_view value) {
    if (value.empty())
      return 0;
    const auto offset = table.size();
    table.insert(table.end(), value.begin(), value.end());
    table.push_back(0);
    return offset;
  }

  void symbol(std::string_view label, Byte info, Section section, std::size_t start,
              std::size_t size) {
    little(symbols, name(strings, label), 4);
    symbols.push_back(info);
    symbols.push_back(0);
    little(symbols, section, 2);
    little(symbols, start, 8);
    little(symbols, size, 8);
  }

  void function(std::string_view label, std::size_t start) {
    symbol(label, 0x12, Text, start, text.here() - start); // STB_GLOBAL | STT_FUNC
  }

  void literal_address(std::string_view bytes) {
    if (bytes.size() >= max_section - constants.size() || relocations.size() > max_section - 24)
      throw Rejection{"native literal pool or relocations exceed 16 MiB"};
    text.emit({0x48, 0x8d, 0x0d}); // lea rcx, [rip + disp32]
    little(relocations, text.word(), 8);
    little(relocations, (std::uint64_t{1} << 32) | 2, 8);
    little(relocations, static_cast<std::uint64_t>(constants.size()) - 4, 8);
    constants.insert(constants.end(), bytes.begin(), bytes.end());
    constants.push_back(0);
  }

  Bytes finish() const {
    Bytes file{0x7f, 'E', 'L', 'F', 2, 1, 1};
    file.resize(16);
    little(file, 1, 2);  // ET_REL
    little(file, 62, 2); // EM_X86_64
    little(file, 1, 4);
    file.resize(40);     // no virtual entry or program table
    little(file, 64, 8); // section headers immediately follow the file header
    little(file, 0, 4);
    little(file, 64, 2);
    little(file, 0, 4); // e_phentsize and e_phnum
    little(file, 64, 2);
    little(file, Count, 2);
    little(file, Names, 2);

    Bytes names{0};
    const std::array<std::string_view, Count> labels{
      "", ".text", ".rodata", ".rela.text", ".symtab", ".strtab", ".shstrtab", ".note.GNU-stack"};
    std::array<std::size_t, Count> offsets{};
    for (unsigned i = 1; i < Count; ++i)
      offsets[i] = name(names, labels[i]);

    Bytes payload;
    const auto section = [&](Section index, unsigned type, unsigned flags, const Bytes &data,
                             unsigned align, unsigned link = 0, unsigned info = 0,
                             unsigned entry = 0) {
      while (payload.size() % align != 0)
        payload.push_back(0);
      little(file, offsets[index], 4);
      little(file, type, 4);
      little(file, flags, 8);
      little(file, 0, 8);
      little(file, 64 * (Count + 1) + payload.size(), 8);
      little(file, data.size(), 8);
      little(file, link, 4);
      little(file, info, 4);
      little(file, align, 8);
      little(file, entry, 8);
      payload.insert(payload.end(), data.begin(), data.end());
    };
    file.resize(128); // null section
    section(Text, 1, 6, text.bytes, 16);
    section(ReadOnly, 1, 2, constants, 1);
    section(RelaText, 4, 0x40, relocations, 8, Symtab, Text, 24);
    section(Symtab, 2, 0, symbols, 8, Strtab, 2, 24);
    section(Strtab, 3, 0, strings, 1);
    section(Names, 3, 0, names, 1);
    section(Stack, 1, 0, {}, 1);
    file.insert(file.end(), payload.begin(), payload.end());
    return file;
  }
};

} // namespace nebula::codegen::x86_64
