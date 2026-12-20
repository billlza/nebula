#pragma once

#include "codegen/backend.hpp"
#include "codegen/constant_returns.hpp"

#include <algorithm>
#include <cstddef>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::codegen::c_abi {

// Keep declarations, implementations and the versioned signature in lockstep.
// An unsupported type reaching the backend is a compiler contract violation.
struct Scalar {
  const char *c;
  const char *cpp;
  const char *code;
};

inline Scalar scalar(const frontend::Ty &ty) {
  using Kind = frontend::Ty::Kind;
  switch (ty.kind) {
  case Kind::Int:
    return {"int64_t", "std::int64_t", "i64"};
  case Kind::Float:
    return {"double", "double", "f64"};
  case Kind::Bool:
    return {"bool", "bool", "bool"};
  case Kind::Void:
    return {"void", "void", "void"};
  default:
    throw std::logic_error("invalid C ABI type: " + frontend::ty_to_string(ty));
  }
}

// Preserve the original identity even when two source names have the same
// legacy C spelling. Keep both C identifiers and string literals ASCII-only.
inline std::string encode(std::string_view name) {
  constexpr char hex[] = "0123456789abcdef";
  std::string out;
  for (const unsigned char c : name) {
    if ((c >= 'a' && c <= 'z') || (c >= 'A' && c < 'Z') || (c >= '0' && c <= '9')) {
      out.push_back(static_cast<char>(c));
    } else {
      out.push_back('Z');
      out.push_back(hex[c >> 4]);
      out.push_back(hex[c & 15]);
    }
  }
  return out;
}

inline std::string contract(const CAbiFunction &fn) {
  std::string key = fn.export_name + ":" + encode(fn.qualified_name.module_name) + "." +
                    encode(fn.local_name) + "(";
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    if (i)
      key += ",";
    key += scalar(fn.params[i].ty).code;
  }
  return key + ")->" + scalar(fn.ret).code;
}

using Table = std::vector<const CAbiFunction *>;

inline std::map<std::string, Table> tables(const std::vector<CAbiFunction> &exports) {
  std::map<std::string, Table> result;
  for (const auto &fn : exports) {
    if (!fn.host_callbacks.empty()) continue;
    result["nbl_abi_" + encode(fn.qualified_name.package_name)].push_back(&fn);
  }
  for (auto &entry : result) {
    std::ranges::sort(entry.second, {}, &CAbiFunction::export_name);
  }
  return result;
}

enum class ParameterForm { Wrapper, Prototype, Member };

inline std::string parameters(const CAbiFunction &fn, ParameterForm form) {
  const bool cpp = form == ParameterForm::Wrapper;
  if (fn.params.empty())
    return cpp ? "" : "void";
  std::string result;
  for (const auto &param : fn.params) {
    if (param.is_ref || param.ty.kind == frontend::Ty::Kind::Void)
      throw std::logic_error("invalid C ABI parameter: " + param.name);
    const auto type = scalar(param.ty);
    if (!result.empty())
      result += ", ";
    result += cpp ? type.cpp : type.c;
    if (form != ParameterForm::Member)
      result += " " + param.name;
  }
  return result;
}

inline void emit_wrapper(auto &out, const CAbiFunction &fn,
                         const detail::FunctionSymbolMap &symbols) {
  const auto id = nir::qualified_identity(fn.qualified_name, fn.local_name);
  std::string call = "::" + symbols.at(id).name + "(";
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    if (i)
      call += ", ";
    call += fn.params[i].name;
  }
  call += ");";
  if (fn.ret.kind != frontend::Ty::Kind::Void)
    call = "return " + call;
  const auto ret = scalar(fn.ret).cpp;
  const auto params = parameters(fn, ParameterForm::Wrapper);
  out.line("extern \"C\" NEBULA_CABI_EXPORT ", ret, " ", fn.export_name, "(", params, ") {");
  out.line("  ", call);
  out.line("}");
  // Keep the direct export unchanged. The table uses a local entry point
  // with the same C signature that cannot unwind through a C caller.
  out.line("namespace nebula::abi_entries {");
  out.line("extern \"C\" {");
  out.line("static ", ret, " nbl_entry_", fn.export_name, "(", params, ") noexcept {");
  out.line("  ", call);
  out.line("}");
  // Name the exact C pointer type here. The global public name may also
  // have a C++ overload from an unrelated extern declaration.
  out.line("static constexpr ", ret, " (*slot_", fn.export_name, ")(", params, ") = &nbl_entry_",
           fn.export_name, ";");
  out.line("}");
  out.line("}");
  out.blank();
}

inline void emit_wrappers(auto &out, const std::vector<CAbiFunction> &exports,
                          const detail::FunctionSymbolMap &symbols) {
  if (exports.empty())
    return;
  out.line("#if defined(_WIN32)");
  out.line("#define NEBULA_CABI_EXPORT __declspec(dllexport)");
  out.line("#else");
  out.line("#define NEBULA_CABI_EXPORT");
  out.line("#endif");
  out.blank();
  for (const auto &fn : exports)
    if (fn.host_callbacks.empty()) emit_wrapper(out, fn, symbols);
  for (const auto &[prefix, table] : tables(exports)) {
    out.line("extern \"C\" NEBULA_CABI_EXPORT const void* ", prefix, "_lookup(");
    out.line(
      "    std::uint32_t version, const char* key, std::uint64_t size, std::uint64_t width) {");
    // Sort by the complete wire key, not just the public symbol. Lookup
    // is logarithmic even when many methods have equally long names.
    std::map<std::string, std::string> entries;
    std::size_t longest = 0;
    for (const auto* fn : table) {
      auto key = contract(*fn);
      longest = std::max(longest, key.size());
      entries.emplace(std::move(key), "::nebula::abi_entries::slot_" + fn->export_name);
    }
    out.line("  if (version != 1 || !key || size > ", std::to_string(longest), ") return nullptr;");
    out.line("  struct Entry { std::string_view key; std::uint64_t width; const void* slot; };");
    out.line("  static constexpr Entry entries[] = {");
    for (const auto& [key, slot] : entries)
      out.line("    {\"", key, "\", sizeof(", slot, "), &", slot, "},");
    out.line("  };");
    out.line("  const std::string_view query(key, static_cast<std::size_t>(size));");
    out.line("  const auto* end = entries + ", std::to_string(entries.size()), ";");
    out.line("  const auto* match = std::lower_bound(entries, end, query,");
    out.line("    [](const Entry& e, std::string_view name) { return e.key < name; });");
    out.line("  if (match == end || match->key != query || match->width != width) return nullptr;");
    out.line("  return match->slot;");
    out.line("}");
    out.blank();
  }
}

// The table layout is local to this header. Resolve every requested symbol
// into a temporary so new exports do not move a slot in an older host and a
// missing or incompatible symbol cannot leave a partially updated table.
inline void emit_table(std::ostringstream &out, const std::string &prefix, const Table &table) {
  out << "\nNEBULA_CABI_API const void *" << prefix << "_lookup(\n"
      << "    uint32_t version, const char *key, uint64_t size, uint64_t width);\n\n"
      << "typedef struct " << prefix << "_v1 {\n";
  for (const auto *fn : table) {
    out << "  " << scalar(fn->ret).c << " (*" << fn->export_name << ")("
        << parameters(*fn, ParameterForm::Member) << ");\n";
  }
  out << "} " << prefix << "_v1;\n\n"
      << "static inline bool " << prefix << "_bind_v1(" << prefix << "_v1 *out) {\n"
      << "  " << prefix << "_v1 pending;\n"
      << "  const void *slot;\n"
      << "  if (!out) return false;\n";
  for (const auto *fn : table) {
    const auto key = contract(*fn);
    const auto field = "pending." + fn->export_name;
    out << "  slot = " << prefix << "_lookup(1, \"" << key << "\", " << std::to_string(key.size())
        << ", sizeof(" << field << "));\n"
        << "  if (!slot) return false;\n"
        << "  memcpy(&" << field << ", slot, sizeof(" << field << "));\n";
  }
  out << "  *out = pending;\n"
      << "  return true;\n"
      << "}\n";
}

inline std::string header(const std::vector<CAbiFunction> &exports, std::string_view stem,
                          std::string_view host_declarations = {}) {
  std::ostringstream out;
  const auto groups = tables(exports);
  const auto guard =
    "NEBULA_CABI_" + (groups.size() == 1 ? groups.begin()->first : encode(stem)) + "_H";
  out << "#ifndef " << guard << "\n#define " << guard << "\n\n"
      << "#include <stdbool.h>\n#include <stdint.h>\n#include <string.h>\n\n"
      << "#if defined(__cplusplus)\nextern \"C\" {\n#endif\n\n"
      << "#define NEBULA_CABI_API\n\n";
  for (const auto &fn : exports) {
    if (!fn.host_callbacks.empty()) continue;
    out << "NEBULA_CABI_API " << scalar(fn.ret).c << " " << fn.export_name << "("
        << parameters(fn, ParameterForm::Prototype) << ");\n";
  }
  for (const auto &[prefix, table] : groups)
    emit_table(out, prefix, table);
  out << host_declarations;
  out << "\n#if defined(__cplusplus)\n}\n#endif\n\n#endif\n";
  return out.str();
}

} // namespace nebula::codegen::c_abi
