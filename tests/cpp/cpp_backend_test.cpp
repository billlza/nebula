#include "codegen/cpp_backend.hpp"
#include "codegen/symbol_names.hpp"

#include <barrier>
#include <cstdlib>
#include <iostream>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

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

bool check_harness_linkage() {
  using nebula::codegen::emitted_cpp_function_name;
  using nebula::codegen::EmitOptions;
  using nebula::codegen::MainMode;
  Program program;
  const auto add = [&](std::string name, bool external, std::vector<std::string> annotations) {
    auto& fn = std::get<Function>(program.items.emplace_back().node);
    fn.name = std::move(name);
    fn.qualified_name = {"sample", "main", fn.name};
    fn.annotations = std::move(annotations);
    fn.is_extern = external;
    if (!external) fn.body.emplace();
    return emitted_cpp_function_name(fn);
  };
  const auto helper = add("helper", false, {});
  const auto exported = add("interface_entry", false, {"export", "abi_c"});
  const auto imported = add("native_entry", true, {});
  const auto test = add("example_test", false, {"test"});
  const auto bench = add("example_bench", false, {"bench"});

  for (const auto mode : {MainMode::None, MainMode::CallMainIfPresent,
                          MainMode::RunTests, MainMode::RunBench}) {
    EmitOptions options;
    options.main_mode = mode;
    const auto cpp = nebula::codegen::emit_cpp23(program, {}, options);
    const bool driver = mode == MainMode::RunTests || mode == MainMode::RunBench;
    const std::string prefix = driver ? "\ninline auto " : "\nauto ";
    for (const auto& name : {helper, test, bench}) {
      const auto signature = prefix + name + "() -> void";
      if (cpp.find(signature + ";") == std::string::npos ||
          cpp.find(signature + " {") == std::string::npos) return false;
    }
    if (cpp.find("\nauto " + exported + "() -> void {") == std::string::npos ||
        cpp.find("\nvoid " + imported + "();") == std::string::npos) return false;
    if (mode == MainMode::RunTests && cpp.find(test + "();") == std::string::npos) return false;
    if (mode == MainMode::RunBench && cpp.find(bench + "();") == std::string::npos) return false;
  }
  auto app = EmitOptions::for_executable();
  const auto cpp = nebula::codegen::emit_cpp23(program, {}, app);
  if (app.main_mode != MainMode::CallMainIfPresent ||
      cpp.find("\ninline auto " + helper + "() -> void;") == std::string::npos ||
      cpp.find("\ninline auto " + helper + "() -> void {") == std::string::npos ||
      cpp.find("\nauto " + exported + "() -> void {") == std::string::npos ||
      cpp.find("\nvoid " + imported + "();") == std::string::npos) return false;

  app.main_mode = MainMode::None;
  const auto library = nebula::codegen::emit_cpp23(program, {}, app);
  return library.find("\nauto " + helper + "() -> void {") != std::string::npos;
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
  if (!check_harness_linkage()) {
    std::cerr << "unexpected linkage or missing harness call\n";
    return EXIT_FAILURE;
  }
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
