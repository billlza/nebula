#include "codegen/cpp_backend.hpp"
#include "codegen/symbol_names.hpp"

#include <barrier>
#include <cstdlib>
#include <initializer_list>
#include <iostream>
#include <locale>
#include <memory>
#include <string>
#include <string_view>
#include <thread>
#include <utility>
#include <vector>

namespace {
using namespace nebula::nir;

bool check_symbol_spelling() {
  struct Grouped final : std::numpunct<char> {
    char do_thousands_sep() const override { return ','; }
    std::string do_grouping() const override { return "\3"; }
  };
  Function fn;
  fn.name = "helper";
  fn.qualified_name = {"sample", "main", fn.name};
  // Exercise an embedding application's locale before starting any workers.
  const auto previous = std::locale::global(std::locale(std::locale::classic(), new Grouped));
  const auto name = nebula::codegen::emitted_cpp_function_name(fn);
  const auto short_hash = nebula::codegen::stable_symbol_hash("pkg::module::sample_12300");
  std::locale::global(previous);
  return name == "__nebula_fn_973f97894b2e3df8_helper" && short_hash == "3bc2d46a15edd2";
}

bool check_function_order() {
  Program program;
  const auto add = [&](const char* name, std::initializer_list<const char*> callees) {
    auto& fn = std::get<Function>(program.items.emplace_back().node);
    fn.name = name;
    fn.qualified_name = {"sample", "main", name};
    fn.annotations = {"test"};
    auto& body = fn.body.emplace();
    for (const auto* target : callees) {
      auto expr = std::make_unique<Expr>();
      expr->ty = Ty::Void();
      auto& call = expr->node.emplace<Expr::Call>();
      call.callee = target;
      call.resolved_callee = nebula::frontend::QualifiedName{"sample", "main", target};
      body.stmts.emplace_back().node = Stmt::ExprStmt{std::move(expr)};
    }
  };
  add("top", {"left", "right", "left"});
  add("left", {"leaf"});
  add("right", {"leaf"});
  add("leaf", {});
  add("loop_a", {"loop_b"});
  add("loop_b", {"loop_a", "held"});
  add("held", {});

  nebula::codegen::EmitOptions options;
  options.main_mode = nebula::codegen::MainMode::RunTests;
  const auto cpp = nebula::codegen::emit_cpp23(program, {}, options);
  const auto position = [&](const std::string& name) { return cpp.find("[test] " + name + "\\n"); };
  for (const auto& item : program.items) {
    const auto& name = std::get<Function>(item.node).name;
    const auto pos = position(name);
    if (pos == std::string::npos || pos != cpp.rfind("[test] " + name + "\\n")) return false;
  }
  // Shared callees precede both callers. Cyclic components and their
  // descendants retain the previous reverse source order in the driver.
  return position("leaf") < position("left") && position("leaf") < position("right") &&
         position("left") < position("top") && position("right") < position("top") &&
         position("held") < position("loop_b") && position("loop_b") < position("loop_a");
}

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

bool check_string_length_calls() {
  Program program;
  program.items.resize(2);
  auto& external = std::get<Function>(program.items.front().node);
  external.name = "__nebula_rt_string_len";
  external.qualified_name = {"sample", "main", external.name};
  external.is_extern = true;
  external.params = {{{}, 1, false, "value", Ty::String()}};
  external.ret = Ty::Int();

  auto& caller = std::get<Function>(program.items.back().node);
  caller.name = "measure";
  caller.qualified_name = {"sample", "main", caller.name};
  caller.ret = Ty::Int();
  auto input = std::make_unique<Expr>();
  input->ty = Ty::String();
  input->node = Expr::StringLit{std::string("a\0b", 3)};
  auto expression = std::make_unique<Expr>();
  expression->ty = Ty::Int();
  auto& call = expression->node.emplace<Expr::Call>();
  call.callee = external.name;
  call.resolved_callee = external.qualified_name;
  call.args.push_back(std::move(input));
  caller.body.emplace().stmts.emplace_back().node = Stmt::Return{std::move(expression)};

  const auto code = [&] { return nebula::codegen::emit_cpp23(program, {}); };
  const auto lowered = [](const std::string& cpp) {
    return cpp.find("nebula::rt::string_byte_count(") != std::string::npos;
  };
  const auto direct = code();
  if (!lowered(direct) ||
      direct.find("nebula::rt::string_byte_count(std::string_view(") == std::string::npos ||
      direct.find("__nebula_rt_string_len(std::string value);") == std::string::npos) return false;

  call.kind = CallKind::Indirect;
  if (lowered(code())) return false;
  call.kind = CallKind::Direct;
  call.args_ref = {true};
  if (lowered(code())) return false;
  call.args_ref = {false};
  if (!lowered(code())) return false;
  call.resolved_callee->module_name = "other";
  if (lowered(code())) return false;
  call.resolved_callee = external.qualified_name;
  external.is_async = true;
  if (lowered(code())) return false;
  external.is_async = false;
  external.ret = Ty::Bool();
  if (lowered(code())) return false;
  external.ret = Ty::Int();
  external.params.front().is_ref = true;
  if (lowered(code())) return false;
  external.params.front().is_ref = false;
  external.is_extern = false;
  external.body.emplace().stmts.emplace_back().node = Stmt::Return{std::make_unique<Expr>()};
  auto& value = *std::get<Stmt::Return>(external.body->stmts.back().node).value;
  value.ty = Ty::Int();
  value.node = Expr::IntLit{37};
  return !lowered(code());
}

bool check_response_fields() {
  Program program;
  auto& fn = std::get<Function>(program.items.emplace_back().node);
  fn.name = "status_code";
  fn.qualified_name = {"sample", "main", fn.name};
  fn.ret = Ty::Int();
  auto& stmts = fn.body.emplace().stmts;
  const auto expr = [](Ty ty, auto node) {
    auto value = std::make_unique<Expr>();
    value->ty = std::move(ty);
    value->node = std::move(node);
    return value;
  };
  auto response = Ty::Struct("Response");
  response.qualified_name = nebula::frontend::QualifiedName{"std", "http", "Response"};
  Expr::Call call;
  call.callee = "ok_text";
  call.resolved_callee = nebula::frontend::QualifiedName{"std", "http", call.callee};
  call.args.push_back(expr(Ty::String(), Expr::StringLit{"hello"}));
  stmts.emplace_back().node = Stmt::Let{1, "reply", response, expr(response, std::move(call))};
  stmts.emplace_back().node = Stmt::Return{expr(Ty::Int(), Expr::FieldRef{1, "reply", "status"})};

  const auto projected = [&] {
    const auto code = nebula::codegen::emit_cpp23(program, {});
    return code.find("nebula::rt::http_response_fields(") != std::string::npos;
  };
  if (!projected()) return false;
  auto& target = std::get<Expr::Call>(std::get<Stmt::Let>(stmts.front().node).value->node);
  target.resolved_callee->package_name = "application";
  if (projected()) return false;
  target.resolved_callee->package_name = "std";
  Stmt extra;
  extra.node = Stmt::Let{2, "copy", response,
                         expr(response, Expr::VarRef{1, "reply", std::nullopt})};
  stmts.insert(stmts.begin() + 1, std::move(extra));
  if (projected()) return false;
  stmts[1].node = Stmt::AssignField{1, "reply", "status", Ty::Int(), expr(Ty::Int(), Expr::IntLit{201})};
  return !projected();
}

bool check_message_encoder_abi() {
  Program program;
  auto& fn = std::get<Function>(program.items.emplace_back().node);
  fn.is_extern = true;
  fn.name = "__nebula_thin_host_encode_event_text";
  fn.qualified_name = {"nebula-thin-host-bridge", "host_bridge", fn.name};
  fn.ret = Ty::String();
  auto json = Ty::Struct("Json");
  json.qualified_name = nebula::frontend::QualifiedName{"std", "json", "Json"};
  fn.params = {{{}, 1, false, "kind", Ty::String()},
               {{}, 2, false, "data", json},
               {{}, 3, false, "terminal", Ty::Bool()},
               {{}, 4, false, "id", Ty::String()},
               {{}, 5, false, "revision", Ty::Int()}};
  const auto emits = [&](bool borrowed) {
    const std::string prefix = borrowed ? "const std::string& kind, const nebula::rt::JsonValue& data, "
                                        : "std::string kind, nebula::rt::JsonValue data, ";
    const std::string suffix = borrowed ? "bool terminal, const std::string& id, std::int64_t revision);"
                                        : "bool terminal, std::string id, std::int64_t revision);";
    return nebula::codegen::emit_cpp23(program, {}).find(fn.name + "(" + prefix + suffix) !=
           std::string::npos;
  };
  if (!emits(false)) return false;
  fn.annotations = {"param0_noescape", "param1_noescape", "param3_noescape"};
  if (!emits(false)) return false;
  fn.annotations.emplace_back("returns_fresh");
  if (!emits(true)) return false;
  fn.qualified_name.package_name = "application";
  if (!emits(false)) return false;
  fn.qualified_name.package_name = "nebula-thin-host-bridge";
  fn.ret = Ty::Int();
  if (!emits(false)) return false;
  fn.ret = Ty::String();
  fn.annotations.emplace_back("returns_param1");
  if (!emits(false)) return false;
  fn.annotations = {"returns_fresh", "param0_noescape", "param1_noescape"};
  return emits(false);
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

bool check_crypto_parameter_abi() {
  Program program;
  auto& fn = std::get<Function>(program.items.emplace_back().node);
  fn.is_extern = true;
  fn.name = "__nebula_crypto_ml_dsa_65_verify";
  fn.qualified_name = {"nebula-crypto", "pqc.sign", fn.name};
  fn.ret = Ty::Bool();
  const auto type = [](const char* package, const char* module, const char* name) {
    auto result = Ty::Struct(name);
    result.qualified_name = nebula::frontend::QualifiedName{package, module, name};
    return result;
  };
  fn.params.push_back({{}, 1, false, "key", type("nebula-crypto", "pqc.sign", "MlDsa65PublicKey")});
  fn.params.push_back({{}, 2, false, "message", type("std", "bytes", "Bytes")});
  fn.params.push_back({{}, 3, false, "signature", type("nebula-crypto", "pqc.sign", "MlDsa65Signature")});
  const auto emits = [&](bool borrow) {
    const std::string arg = borrow ? "const nebula::rt::Bytes& " : "nebula::rt::Bytes ";
    const std::string expected = fn.name + "(" + arg + "key, " + arg + "message, " + arg + "signature);";
    return nebula::codegen::emit_cpp23(program, {}).find(expected) != std::string::npos;
  };
  if (!emits(false)) return false;
  fn.annotations = {"param0_noescape", "param1_noescape"};
  if (!emits(false)) return false;
  fn.annotations.emplace_back("param2_noescape");
  if (!emits(true)) return false;
  for (const auto* conflict : {"returns_param1", "param0_may_escape", "param3_noescape"}) {
    fn.annotations.emplace_back(conflict);
    if (!emits(false)) return false;
    fn.annotations.pop_back();
  }
  fn.params.back().ty = type("nebula-crypto", "pqc.sign", "MlDsa65PublicKey");
  if (!emits(false)) return false;
  fn.params.pop_back();
  fn.annotations.pop_back();
  const auto code = nebula::codegen::emit_cpp23(program, {});
  return code.find(fn.name + "(nebula::rt::Bytes key, nebula::rt::Bytes message);") != std::string::npos;
}

} // namespace

int main() {
  if (!check_function_order()) {
    std::cerr << "unexpected function order or repeated test entry\n";
    return EXIT_FAILURE;
  }
  if (!check_symbol_spelling()) {
    std::cerr << "locale-dependent symbol spelling\n";
    return EXIT_FAILURE;
  }
  if (!check_harness_linkage()) {
    std::cerr << "unexpected linkage or missing harness call\n";
    return EXIT_FAILURE;
  }
  if (!check_string_length_calls()) {
    std::cerr << "string length call changed the owning ABI or missed the direct read\n";
    return EXIT_FAILURE;
  }
  if (!check_response_fields()) {
    std::cerr << "unexpected response field projection\n";
    return EXIT_FAILURE;
  }
  if (!check_crypto_parameter_abi()) {
    std::cerr << "unexpected multi-argument crypto parameter ABI\n";
    return EXIT_FAILURE;
  }
  if (!check_message_encoder_abi()) {
    std::cerr << "unexpected message encoder ABI\n";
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
