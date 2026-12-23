#pragma once

#include "codegen/c_abi.hpp"
#include "codegen/host_dispatch_utf8.hpp"
#include "frontend/host_interface.hpp"

#include <algorithm>
#include <cstddef>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace nebula::codegen::host_dispatch {

using c_abi::encode;
using frontend::Ty;

inline std::string identity(const frontend::QualifiedName &name) {
  return encode(name.package_name) + "_" + encode(name.module_name) + "_" + encode(name.local_name);
}

inline bool is_receiver(const nir::StructDef &record) {
  return record.name.ends_with(frontend::host_interface::receiver_suffix);
}

inline bool is_receiver(const nir::Item &item) {
  const auto *record = std::get_if<nir::StructDef>(&item.node);
  return record && is_receiver(*record);
}

inline void describe(CAbiFunction &fn, const nir::Program &program) {
  const auto receiver = frontend::host_interface::receiver(fn.params.at(0).ty);
  for (const auto &item : program.items) {
    const auto *def = std::get_if<nir::StructDef>(&item.node);
    if (def && def->qualified_name == receiver.qualified_name && !def->fields.empty()) {
      for (const auto &field : def->fields) {
        if (!field.name.starts_with(frontend::host_interface::callback_prefix) ||
            field.ty.kind != Ty::Kind::Callable || !field.ty.callable_ret)
          throw std::logic_error("invalid host callback field: " + field.name);
      }
      fn.export_name = "nbl_dispatch_" + identity(fn.qualified_name) + "_lookup_v1";
      fn.host_callbacks = def->fields;
      return;
    }
  }
  throw std::logic_error("missing host interface record for " + fn.local_name);
}

inline std::string interface_id(const CAbiFunction &fn) {
  return identity(*fn.params.front().ty.qualified_name);
}

inline std::string callback_name(const nir::Field &method) {
  constexpr auto prefix = frontend::host_interface::callback_prefix;
  return "call_" + encode(std::string_view(method.name).substr(prefix.size()));
}

inline std::string type_codes(const std::vector<Ty> &args, const Ty &ret) {
  std::string result = "(";
  for (std::size_t i = 0; i < args.size(); ++i) {
    if (i)
      result += ",";
    result += utf8::code(args[i]);
  }
  return result + ")->" + utf8::code(ret);
}

// The frontend's requirement map orders all fields by the original method
// name, independent of declaration order. Include even unused signatures.
inline std::string provider_key(const CAbiFunction &fn) {
  std::string key = interface_id(fn) + "{";
  for (const auto &method : fn.host_callbacks)
    key +=
      callback_name(method) + type_codes(method.ty.callable_params, *method.ty.callable_ret) + ";";
  return key + "}";
}

inline std::string consumer_key(const CAbiFunction &fn) {
  std::vector<Ty> args;
  for (std::size_t i = 1; i < fn.params.size(); ++i)
    args.push_back(fn.params[i].ty);
  return identity(fn.qualified_name) + ":" + provider_key(fn) + type_codes(args, fn.ret);
}

// Keep a single fixed envelope on the wire, shared by all providers. The
// callback record remains opaque until its full contract and size match.
inline constexpr std::string_view provider_types = R"(
#ifndef NBL_HOST_PROVIDER_V1_DEFINED
#define NBL_HOST_PROVIDER_V1_DEFINED
enum {
  NBL_HOST_OK = 0,
  NBL_HOST_ABI_MISMATCH = 1,
  NBL_HOST_INVALID_ARGUMENT = 2,
  NBL_HOST_RETAIN_FAILED = 3,
  NBL_HOST_PANIC = 4,
  NBL_HOST_ALLOCATION_FAILED = 5
};
typedef struct nbl_host_provider_v1 {
  uint64_t size;
  uint32_t version;
  const char *key;
  uint64_t key_size;
  const void *callbacks;
  uint64_t width;
  void *object;
} nbl_host_provider_v1;
#endif
)";

// Private receiver definitions precede the exported wrappers, including in
// executables that only pack local values. Emit their native types once.
inline bool emit_callable_support(auto &out, const nir::Program &program) {
  out.line("#include <functional>");
  const bool needed = std::ranges::any_of(program.items, [](const auto &item) {
    if (const auto *record = std::get_if<nir::StructDef>(&item.node))
      return is_receiver(*record) && utf8::has_text(record->fields);
    const auto *fn = std::get_if<nir::Function>(&item.node);
    return fn && frontend::host_interface::protocol(fn->annotations, "host_export") ==
                   frontend::host_interface::Protocol::Utf8;
  });
  if (needed) {
    out.line("#include <stdint.h>");
    out.line("extern \"C\" {");
    out.line(provider_types);
    out.line(utf8::declarations);
    out.line("}");
    out.line(utf8::runtime);
  }
  return needed;
}

inline void emit_tables(std::ostringstream &out, const std::vector<CAbiFunction> &exports,
                        bool helpers) {
  std::set<std::string> emitted;
  for (const auto &fn : exports) {
    if (fn.host_callbacks.empty())
      continue;
    const auto prefix = "nbl_host_" + interface_id(fn);
    if (!emitted.insert(prefix).second)
      continue;
    const auto table = prefix + "_v1";
    const auto key = provider_key(fn);
    out << "\n#ifndef " << table << "_DEFINED\n#define " << table << "_DEFINED\n"
        << "typedef struct " << table << " {\n"
        << "  bool (*retain)(void *);\n  void (*release)(void *);\n";
    for (const auto &method : fn.host_callbacks) {
      const auto &ret = *method.ty.callable_ret;
      out << "  " << (utf8::text(ret) ? "bool" : c_abi::scalar(ret).c) << " (*"
          << callback_name(method) << ")(void *";
      for (const auto &arg : method.ty.callable_params)
        out << ", " << utf8::argument(arg);
      if (utf8::text(ret))
        out << ", nbl_host_utf8_sink_v1";
      out << ");\n";
    }
    out << "} " << table << ";\n";
    if (helpers) {
      out << "static inline nbl_host_provider_v1 " << prefix << "_provide_v1(\n"
          << "    void *object, const " << table << " *callbacks) {\n"
          << "  nbl_host_provider_v1 provider = {sizeof(nbl_host_provider_v1), 1, \"" << key
          << "\", " << std::to_string(key.size()) << ", callbacks, sizeof(*callbacks), object};\n"
          << "  return provider;\n}\n";
    }
    out << "#endif\n";
  }
}

inline std::string parameters(const CAbiFunction &fn) {
  std::string result = "const nbl_host_provider_v1 *provider";
  for (std::size_t i = 1; i < fn.params.size(); ++i)
    result += ", " + std::string(utf8::argument(fn.params[i].ty)) + " arg" + std::to_string(i);
  if (fn.ret.kind != Ty::Kind::Void)
    result += ", " + std::string(utf8::output(fn.ret)) + " *out";
  return result;
}

inline std::string arguments(const CAbiFunction &fn, bool owned = false) {
  std::string result;
  for (std::size_t i = 1; i < fn.params.size(); ++i) {
    if (owned && utf8::text(fn.params[i].ty))
      result += ", std::move(text" + std::to_string(i) + ")";
    else
      result += ", arg" + std::to_string(i);
  }
  return result;
}

inline bool has_adapters(const std::vector<CAbiFunction> &exports) {
  return std::ranges::any_of(exports, [](const auto &fn) { return !fn.host_callbacks.empty(); });
}

inline std::string declarations(const std::vector<CAbiFunction> &exports) {
  if (!has_adapters(exports))
    return {};
  std::ostringstream out;
  out << provider_types;
  if (std::ranges::any_of(exports, utf8::uses_text))
    out << utf8::declarations;
  emit_tables(out, exports, true);
  for (const auto &fn : exports) {
    if (fn.host_callbacks.empty())
      continue;
    const auto key = consumer_key(fn);
    const auto params = parameters(fn);
    out << "\nNEBULA_CABI_API const void *" << fn.export_name << "(\n"
        << "    uint32_t version, const char *key, uint64_t size, uint64_t width);\n"
        << "static inline int32_t nbl_dispatch_" << identity(fn.qualified_name) << "_v1(" << params
        << ") {\n"
        << "  int32_t (*entry)(" << params << ");\n"
        << "  const void *slot = " << fn.export_name << "(1, \"" << key << "\", "
        << std::to_string(key.size()) << ", sizeof(entry));\n"
        << "  if (!slot) return NBL_HOST_ABI_MISMATCH;\n"
        << "  memcpy(&entry, slot, sizeof(entry));\n"
        << "  return entry(provider" << arguments(fn)
        << (fn.ret.kind == Ty::Kind::Void ? "" : ", out") << ");\n}\n";
  }
  return out.str();
}

// Host methods have fixed signatures. A typed pointer next to
// the shared owner is sufficient, including for an independently copied
// callback. Avoid allocating a type-erased callable for each method copy.
inline void emit_receiver(auto &out, const nir::StructDef &record, const std::string &name) {
  out.line("struct ", name, " {");
  if (utf8::has_text(record.fields)) {
    out.line("  template<class R, class... A> using Method = nebula::host_utf8::Method<R, A...>;");
  } else {
    out.line("  template<class R, class... A> struct Method {");
    out.line("    std::shared_ptr<void> owner;");
    out.line("    R (*invoke)(void *, A...);");
    out.line("    R operator()(A... args) const { return invoke(owner.get(), args...); }");
    out.line("  };");
  }
  for (const auto &field : record.fields) {
    std::string types(utf8::value(*field.ty.callable_ret));
    for (const auto &arg : field.ty.callable_params)
      types += ", " + std::string(utf8::value(arg));
    out.line("  Method<", types, "> ", field.name, ";");
  }
  out.line("};");
  out.blank();
}

inline void emit_entry(auto &out, const CAbiFunction &fn, const std::string &target,
                       const std::string &receiver, PanicPolicy panic_policy, bool text_support) {
  const auto key = provider_key(fn);
  const auto table = "nbl_host_" + interface_id(fn) + "_v1";
  const auto name = "entry_" + identity(fn.qualified_name);
  const bool result = fn.ret.kind != Ty::Kind::Void;
  out.line("static int32_t ", name, "(", parameters(fn), ") noexcept {");
  out.line("  if (!provider", result ? " || !out" : "", ") return NBL_HOST_INVALID_ARGUMENT;");
  if (utf8::text(fn.ret)) {
    out.line("  if (out->view.data || out->view.size || out->owner || out->release)");
    out.line("    return NBL_HOST_INVALID_ARGUMENT;");
  }
  out.line("  if (provider->size != sizeof(*provider) || provider->version != 1 ||");
  out.line("      !provider->key || provider->key_size != ", std::to_string(key.size()), " ||");
  out.line("      provider->width != sizeof(", table, ") ||");
  out.line("      std::string_view(provider->key, ", std::to_string(key.size()), ") != \"", key,
           "\")");
  out.line("    return NBL_HOST_ABI_MISMATCH;");
  out.line("  void *object = provider->object;");
  out.line("  if (!object || !provider->callbacks) return NBL_HOST_INVALID_ARGUMENT;");
  out.line("  ", table, " table;");
  out.line("  std::memcpy(&table, provider->callbacks, sizeof(table));");
  out.line("  if (!table.retain || !table.release) return NBL_HOST_INVALID_ARGUMENT;");
  for (const auto &field : fn.host_callbacks)
    out.line("  if (!table.", callback_name(field), ") return NBL_HOST_INVALID_ARGUMENT;");
  // Complete every input copy before retain can execute provider code.
  for (std::size_t i = 1; i < fn.params.size(); ++i) {
    if (utf8::text(fn.params[i].ty)) {
      const auto index = std::to_string(i);
      out.line("  std::string text", index, ";");
      out.line("  if (const auto status = nebula::host_utf8::copy(arg", index, ", text", index,
               "); status != NBL_HOST_OK) return status;");
    }
  }
  out.line("  if (!table.retain(object)) return NBL_HOST_RETAIN_FAILED;");
  // shared_ptr calls its deleter even when allocating the control block
  // fails. All callbacks retain the same lease, also across Nebula copies.
  out.line("  try {");
  out.line("    const std::shared_ptr<void> owner(object, table.release);");
  out.line("    ", receiver, " value = ", receiver, "::", frontend::host_interface::variant, "{{");
  for (const auto &method : fn.host_callbacks)
    out.line("      {owner, table.", callback_name(method), "},");
  out.line("    }};");
  const auto call = "::" + target + "(std::move(value)" + arguments(fn, true) + ")";
  if (utf8::text(fn.ret))
    out.line("    *out = nebula::host_utf8::own(", call, ");");
  else
    out.line("    ", result ? "*out = " : "", call, ";");
  out.line("    return NBL_HOST_OK;");
  if (text_support) {
    out.line("  } catch (const nebula::host_utf8::Failure& error) {");
    out.line("    return error.status;");
  }
  if (panic_policy == PanicPolicy::Unwind) {
    out.line("  } catch (const nebula::rt::UserPanic&) {");
    out.line("    return NBL_HOST_PANIC;");
  } else {
    out.line("  } catch (const nebula::rt::UserPanic& panic) {");
    out.line("    __nebula_build_policy::panic(panic.what());");
  }
  out.line("  } catch (const std::bad_alloc&) {");
  out.line("    return NBL_HOST_ALLOCATION_FAILED;");
  out.line("  }");
  out.line("}");
  out.line("static constexpr int32_t (*slot_", name, ")(", parameters(fn), ") = &", name, ";");
}

inline void emit_adapters(auto &out, const std::vector<CAbiFunction> &exports,
                          const detail::FunctionSymbolMap &symbols, const auto &cpp_type,
                          PanicPolicy panic_policy, bool text_support) {
  if (!has_adapters(exports))
    return;
  std::ostringstream types;
  if (!text_support) {
    out.line("#include <stdint.h>");
    types << provider_types;
  }
  emit_tables(types, exports, false);
  out.line("#include <cstring>");
  out.line("extern \"C\" {");
  out.line(types.str());
  out.line("}");
  for (const auto &fn : exports) {
    if (fn.host_callbacks.empty())
      continue;
    const auto key = consumer_key(fn);
    const auto slot = "::nebula::abi_entries::slot_entry_" + identity(fn.qualified_name);
    const auto id = nir::qualified_identity(fn.qualified_name, fn.local_name);
    out.line("namespace nebula::abi_entries {");
    out.line("extern \"C\" {");
    emit_entry(out, fn, symbols.at(id).name, cpp_type(fn.params.front().ty), panic_policy,
               text_support);
    out.line("}");
    out.line("}");
    out.line("extern \"C\" NEBULA_CABI_EXPORT const void *", fn.export_name, "(");
    out.line("    uint32_t version, const char *key, uint64_t size, uint64_t width) {");
    out.line("  if (version != 1 || !key || size != ", std::to_string(key.size()), " ||");
    out.line("      width != sizeof(", slot, ") ||");
    out.line("      std::string_view(key, ", std::to_string(key.size()), ") != \"", key,
             "\") return nullptr;");
    out.line("  return &", slot, ";");
    out.line("}");
    out.blank();
  }
}

} // namespace nebula::codegen::host_dispatch
