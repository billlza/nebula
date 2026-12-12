#include "codegen/cpp_backend.hpp"

#include <barrier>
#include <cstdlib>
#include <iostream>
#include <string>
#include <string_view>
#include <thread>
#include <utility>

namespace {
using namespace nebula::nir;

Program list_types(bool recursive) {
  // The same names have different layouts in separate translation units.
  Program program;
  for (int i = 0; i < 12; ++i) {
    const auto name = "List" + std::to_string(i);
    const auto cell = "Cell" + std::to_string(i);
    EnumDef list;
    list.name = name;
    list.variants.push_back({{}, "Nil", Ty::Void()});
    list.variants.push_back({{}, "Cons", Ty::Struct(cell)});
    StructDef node;
    node.name = cell;
    node.fields.push_back({{}, "tail", recursive ? Ty::Enum(name) : Ty::Int()});
    program.items.emplace_back().node = std::move(list);
    program.items.emplace_back().node = std::move(node);
  }
  return program;
}
bool check_hash_parameter_abi() {
  Program program;
  auto& fn = std::get<Function>(program.items.emplace_back().node);
  fn.is_extern = true;
  fn.name = "__nebula_crypto_hex";
  fn.qualified_name = {"nebula-crypto", "hash", fn.name};
  auto bytes = Ty::Struct("Bytes");
  bytes.qualified_name = nebula::frontend::QualifiedName{"std", "bytes", "Bytes"};
  fn.params.push_back({{}, 1, false, "data", bytes});
  fn.ret = Ty::String();
  const auto declares = [&](std::string_view parameter) {
    const auto cpp = nebula::codegen::emit_cpp23(program, {});
    return cpp.find(fn.name + "(" + std::string(parameter) + " data);") != std::string::npos;
  };

  if (!declares("nebula::rt::Bytes")) return false;
  fn.annotations = {"param0_noescape"};
  if (!declares("const nebula::rt::Bytes&")) return false;
  fn.qualified_name.package_name = "other";
  if (!declares("nebula::rt::Bytes")) return false;
  fn.qualified_name.package_name = "nebula-crypto";
  fn.qualified_name.module_name = "other";
  if (!declares("nebula::rt::Bytes")) return false;
  fn.qualified_name.module_name = "hash";
  fn.annotations = {"param0_may_escape"};
  return declares("nebula::rt::Bytes");
}

} // namespace

int main() {
  if (!check_hash_parameter_abi()) {
    std::cerr << "unexpected hash parameter ABI\n";
    return EXIT_FAILURE;
  }
  const auto recursive = list_types(true);
  const auto flat = list_types(false);
  const nebula::passes::RepOwnerResult ownership{};
  const auto emit = [&](const Program& program) {
    return nebula::codegen::emit_cpp23(program, ownership);
  };
  const auto boxed = emit(recursive);
  const auto plain = emit(flat);
  if (boxed.find("std::shared_ptr<") == std::string::npos ||
      plain.find("std::shared_ptr<") != std::string::npos) {
    std::cerr << "unexpected serial enum layouts\n";
    return EXIT_FAILURE;
  }

  std::barrier start(2);
  const auto check = [&](const Program& program, const std::string& expected) {
    bool consistent = true;
    for (int iteration = 0; iteration < 64; ++iteration) {
      start.arrive_and_wait();
      if (emit(program) != expected) consistent = false;
    }
    return consistent;
  };
  bool recursive_ok = false;
  std::thread worker([&] { recursive_ok = check(recursive, boxed); });
  const bool flat_ok = check(flat, plain);
  worker.join();
  if (!recursive_ok || !flat_ok) {
    std::cerr << "concurrent code generation changed a translation unit's layout\n";
    return EXIT_FAILURE;
  }
  return EXIT_SUCCESS;
}
