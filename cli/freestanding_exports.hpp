#pragma once

#include "boot/freestanding_abi.hpp"
#include "boot/protocol_abi_contract.hpp"
#include "cli/elf_object.hpp"

#include <cstdint>
#include <set>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace nebula::cli {

// The allowlist is supplied by the typed emitter, never by the object, a section
// name or a file alongside it. Object symbol bounds are checked by the caller.
class FreestandingExports {
  struct Range {
    std::uint16_t section;
    std::uint64_t begin;
    std::uint64_t end;
  };

  std::vector<Range> code_;
  std::set<std::string_view> expected_;
  std::set<std::string_view> seen_;

public:
  bool initialize(std::span<const std::string> names) {
    if (names.size() > boot::kMaxScalarExports)
      return false;
    expected_.insert(boot::kUosX86_64PayloadEntrySymbol);
    for (const auto &name : names)
      if (!boot::scalar_export_symbol(name) || !expected_.insert(name).second)
        return false;
    return true;
  }

  ElfInspectionResult accept(std::string_view name, std::uint8_t info, std::uint8_t visibility,
                             std::uint16_t section, bool executable, std::uint64_t value,
                             std::uint64_t size) {
    if (!expected_.contains(name)) {
      if ((info >> 4U) != 0)
        return {false, "global-symbol", "unexpected global or weak ELF symbol"};
      return {true, {}, {}};
    }
    const char *reason =
      name == boot::kUosX86_64PayloadEntrySymbol ? "payload-entry-symbol" : "export-symbol";
    if (info != 0x12 || visibility != 0 || !executable || !size || !seen_.insert(name).second)
      return {false, reason, "expected a single global default-visible function with code"};
    // Even valid-looking names must not alias one another or overlap the entry.
    for (const auto &range : code_)
      if (section == range.section && value < range.end && range.begin < value + size)
        return {false, reason, "overlapping freestanding functions"};
    code_.push_back({section, value, value + size});
    return {true, {}, {}};
  }

  ElfInspectionResult finish() const {
    if (!seen_.contains(boot::kUosX86_64PayloadEntrySymbol))
      return {false, "payload-entry-symbol", "missing freestanding entry"};
    if (seen_.size() != expected_.size())
      return {false, "export-symbol", "missing required freestanding scalar export"};
    return {true, {}, {}};
  }
};

} // namespace nebula::cli
