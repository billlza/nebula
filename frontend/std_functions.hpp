#pragma once

#include "frontend/builtin_types.hpp"
#include "frontend/typed_ast.hpp"

#include <string>
#include <utility>
#include <vector>

namespace nebula::frontend {

inline void install_std_functions(const auto &install) {
  const auto register_std_function = [&](std::string module_name, std::string local_name,
                                         std::vector<std::string> type_params,
                                         std::vector<Ty> params, Ty ret) {
    const QualifiedName qualified = std_name(std::move(module_name), std::move(local_name));
    TFunctionSig sig;
    sig.name = qualified.local_name;
    sig.qualified_name = qualified;
    sig.type_params = std::move(type_params);
    sig.params = std::move(params);
    sig.params_ref.assign(sig.params.size(), false);
    sig.ret = ret;
    sig.body_ret = std::move(ret);
    install(qualified, Span{}, std::move(sig));
  };

  register_std_function("task", "spawn", {"T"}, {future_ty(Ty::TypeParam("T"))},
                        task_ty(Ty::TypeParam("T")));
  for (const auto* op : {"join_scoped", "join_threaded"})
    register_std_function("task", op, {"T"}, {future_ty(Ty::Void()), future_ty(Ty::TypeParam("T"))},
                          future_ty(Ty::TypeParam("T")));
  const auto left = Ty::TypeParam("A"), right = Ty::TypeParam("B");
  register_std_function("task", "join_pair", {"A", "B"}, {future_ty(left), future_ty(right)},
                        future_ty(std_struct_ty("task", "Joined", {left, right})));
  register_std_function("task", "join", {"T"}, {task_ty(Ty::TypeParam("T"))},
                        task_ty(Ty::TypeParam("T")));
  register_std_function("task", "block_on", {"T"}, {future_ty(Ty::TypeParam("T"))},
                        Ty::TypeParam("T"));
  register_std_function("time", "timeout", {"T"}, {duration_ty(), future_ty(Ty::TypeParam("T"))},
                        future_ty(result_ty(Ty::TypeParam("T"), Ty::String())));
}

} // namespace nebula::frontend
