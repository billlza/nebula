#pragma once

#include "nir/ir.hpp"

#include <optional>
#include <string_view>

namespace nebula::nir {

enum class RuntimeAsyncCallKind : std::uint8_t { None, Spawn, Join, JoinScoped, JoinThreaded, JoinPair, BlockOn, Timeout };

inline bool is_direct_std_call(const Expr::Call& call, std::string_view module_name,
                               std::string_view local_name) {
  return call.kind == nebula::nir::CallKind::Direct && call.resolved_callee.has_value() &&
         call.resolved_callee->package_name == "std" &&
         call.resolved_callee->module_name == module_name &&
         call.resolved_callee->local_name == local_name;
}

inline RuntimeAsyncCallKind classify_runtime_async_call(const Expr::Call& call) {
  if (is_direct_std_call(call, "task", "spawn")) return RuntimeAsyncCallKind::Spawn;
  if (is_direct_std_call(call, "task", "join_pair")) return RuntimeAsyncCallKind::JoinPair;
  if (is_direct_std_call(call, "task", "join_threaded")) return RuntimeAsyncCallKind::JoinThreaded;
  if (is_direct_std_call(call, "task", "join_scoped")) return RuntimeAsyncCallKind::JoinScoped;
  if (is_direct_std_call(call, "task", "join")) return RuntimeAsyncCallKind::Join;
  if (is_direct_std_call(call, "task", "block_on")) return RuntimeAsyncCallKind::BlockOn;
  if (is_direct_std_call(call, "time", "timeout")) return RuntimeAsyncCallKind::Timeout;
  return RuntimeAsyncCallKind::None;
}

inline bool is_threaded_join(const Expr::Call& call) {
  return is_direct_std_call(call, "task", "join_threaded") ||
         is_direct_std_call(call, "task", "join_pair");
}

inline bool is_scoped_join(const Expr::Call& call) {
  return is_direct_std_call(call, "task", "join_scoped") || is_threaded_join(call);
}

// Only mark a target when every String parameter accepts a view. Other
// arguments still use normal expression lowering, including user callbacks.
struct RuntimeStdCall {
  std::string_view name;
  bool borrows_string_literals;

  constexpr RuntimeStdCall(const char* target, bool borrows = false)
      : name(target), borrows_string_literals(borrows) {}
};

// A worker may use only the same resolved, synchronous string operations
// that lower to the read-only runtime views. Never trust a local spelling.
inline std::optional<RuntimeStdCall> text_query(const Expr::Call& call) {
  if (call.kind != CallKind::Direct || !call.resolved_callee ||
      call.resolved_callee->package_name != "std" || call.resolved_callee->module_name != "text" ||
      call.args.size() != 1 || call.args.front()->ty.kind != Ty::Kind::String ||
      (!call.args_ref.empty() && (call.args_ref.size() != 1 || call.args_ref.front()))) {
    return std::nullopt;
  }
  const auto& name = call.resolved_callee->local_name;
  if (name == "byte_len") return RuntimeStdCall{"nebula::rt::string_byte_count", true};
  if (name == "line_count") return RuntimeStdCall{"nebula::rt::text_line_count", true};
  if (name == "ascii_word_count") return RuntimeStdCall{"nebula::rt::text_ascii_word_count", true};
  return std::nullopt;
}

inline std::optional<RuntimeStdCall> runtime_std_call(const Expr::Call& call) {
  const auto& qualified = call.resolved_callee;
  if (call.kind == CallKind::Direct && qualified && qualified->package_name == "std") {
    const auto views = [](const char* target) { return RuntimeStdCall{target, true}; };
    if (qualified->module_name == "text") return text_query(call);
    if (qualified->module_name == "bench") {
      if (qualified->local_name == "black_box") return "nebula::rt::black_box";
    }
    if (qualified->module_name == "pin") {
      if (qualified->local_name == "pin_at") return "nebula::rt::pin_at";
      if (qualified->local_name == "pin_read") return "nebula::rt::pin_read";
      if (qualified->local_name == "pin_write") return "nebula::rt::pin_write";
      if (qualified->local_name == "pin_select") return "nebula::rt::pin_select";
    }
    if (qualified->module_name == "vec") {
      if (qualified->local_name == "slice") return "nebula::rt::vec_slice";
      if (qualified->local_name == "at")
        return call.immediate_try ? "nebula::rt::vec_try_at" : "nebula::rt::vec_at";
      if (qualified->local_name == "set_at") return "nebula::rt::vec_set_at";
      if (qualified->local_name == "pop") return "nebula::rt::vec_pop";
      if (qualified->local_name == "push") return "nebula::rt::vec_push";
      if (qualified->local_name == "len") return "nebula::rt::vec_len";
      if (qualified->local_name == "is_empty") return "nebula::rt::vec_is_empty";
      if (qualified->local_name == "get_or") return "nebula::rt::vec_get_or";
    }
    if (qualified->module_name == "bytes") {
      if (qualified->local_name == "from_string") return "nebula::rt::bytes_from_string";
      if (qualified->local_name == "to_string") return "nebula::rt::bytes_to_string_value";
      if (qualified->local_name == "len") return "nebula::rt::bytes_len";
      if (qualified->local_name == "is_empty") return "nebula::rt::bytes_is_empty";
      if (qualified->local_name == "concat") return "nebula::rt::bytes_concat";
      if (qualified->local_name == "equal") return "nebula::rt::bytes_equal";
    }
    if (qualified->module_name == "json") {
      if (qualified->local_name == "parse") return "nebula::rt::json_parse";
      if (qualified->local_name == "stringify") return "nebula::rt::json_stringify";
      if (qualified->local_name == "string_value") return views("nebula::rt::json_string_value");
      if (qualified->local_name == "int_value") return "nebula::rt::json_int_value";
      if (qualified->local_name == "bool_value") return "nebula::rt::json_bool_value";
      if (qualified->local_name == "null_value") return "nebula::rt::json_null_value";
      if (qualified->local_name == "object1") return views("nebula::rt::json_object1");
      if (qualified->local_name == "object2") return views("nebula::rt::json_object2");
      if (qualified->local_name == "object3") return views("nebula::rt::json_object3");
      if (qualified->local_name == "object4") return views("nebula::rt::json_object4");
      if (qualified->local_name == "object5") return views("nebula::rt::json_object5");
      if (qualified->local_name == "object6") return views("nebula::rt::json_object6");
      if (qualified->local_name == "object7") return views("nebula::rt::json_object7");
      if (qualified->local_name == "object8") return views("nebula::rt::json_object8");
      if (qualified->local_name == "object9") return views("nebula::rt::json_object9");
      if (qualified->local_name == "object4_text") return views("nebula::rt::json_object4_text");
      if (qualified->local_name == "get_string") return views("nebula::rt::json_get_string");
      if (qualified->local_name == "get_int") return views("nebula::rt::json_get_int");
      if (qualified->local_name == "get_bool") return views("nebula::rt::json_get_bool");
      if (qualified->local_name == "get_value") return views("nebula::rt::json_get_value");
      if (qualified->local_name == "as_string") return "nebula::rt::json_as_string";
      if (qualified->local_name == "as_int") return "nebula::rt::json_as_int";
      if (qualified->local_name == "as_bool") return "nebula::rt::json_as_bool";
      if (qualified->local_name == "array0") return "nebula::rt::json_array0";
      if (qualified->local_name == "array1") return "nebula::rt::json_array1";
      if (qualified->local_name == "array2") return "nebula::rt::json_array2";
      if (qualified->local_name == "array3") return "nebula::rt::json_array3";
      if (qualified->local_name == "array_builder") return "nebula::rt::json_array_builder";
      if (qualified->local_name == "array_push") return "nebula::rt::json_array_push";
      if (qualified->local_name == "array_build") return "nebula::rt::json_array_build";
      if (qualified->local_name == "array_len") return "nebula::rt::json_array_len";
      if (qualified->local_name == "array_get") return "nebula::rt::json_array_get";
    }
    if (qualified->module_name == "http") {
      // Route wrappers have already projected the request path. The hosted
      // matcher borrows it and any compiled pattern for this call only.
      if (qualified->local_name == "__nebula_rt_http_path_matches") return views("nebula::rt::http_path_matches");
      if (qualified->local_name == "__nebula_rt_http_route_param1") return views("nebula::rt::http_route_param1");
      if (qualified->local_name == "__nebula_rt_http_route_params2") return views("nebula::rt::http_route_params2");
      if (qualified->local_name == "__nebula_rt_http_route_params3") return views("nebula::rt::http_route_params3");
      if (qualified->local_name == "__nebula_rt_http_compiled_path_matches") {
        return views("nebula::rt::http_compiled_path_matches");
      }
      if (qualified->local_name == "__nebula_rt_http_compiled_route_param1") {
        return views("nebula::rt::http_compiled_route_param1");
      }
      if (qualified->local_name == "__nebula_rt_http_compiled_route_params2") {
        return views("nebula::rt::http_compiled_route_params2");
      }
      if (qualified->local_name == "__nebula_rt_http_compiled_route_params3") {
        return views("nebula::rt::http_compiled_route_params3");
      }
      if (qualified->local_name == "text_response") return "nebula::rt::http_text_response";
      if (qualified->local_name == "ok_text") return "nebula::rt::http_ok_text";
      if (qualified->local_name == "bad_request_text") return "nebula::rt::http_bad_request_text";
      if (qualified->local_name == "method_not_allowed_text") return "nebula::rt::http_method_not_allowed_text";
      if (qualified->local_name == "not_found_text") return "nebula::rt::http_not_found_text";
      if (qualified->local_name == "internal_error_text") return "nebula::rt::http_internal_error_text";
      if (qualified->local_name == "read_request") return "__nebula_rt_http_read_request";
      if (qualified->local_name == "header_value") return views("nebula::rt::http_header");
      if (qualified->local_name == "header_value_unique") return views("nebula::rt::http_unique_header");
      if (qualified->local_name == "content_type") return "nebula::rt::http_content_type";
      if (qualified->local_name == "Request_close_connection") return "nebula::rt::http_request_close_connection";
      if (qualified->local_name == "write_response") return "__nebula_rt_http_write_response";
      if (qualified->local_name == "write_response_with_connection") {
        return "__nebula_rt_http_write_response_with_connection";
      }
      if (qualified->local_name == "request1") return "__nebula_rt_http_request1";
      if (qualified->local_name == "request2") return "__nebula_rt_http_request2";
      if (qualified->local_name == "request3") return "__nebula_rt_http_request3";
      if (qualified->local_name == "write_request") return "__nebula_rt_http_write_request";
      if (qualified->local_name == "read_response") return "__nebula_rt_http_read_response";
      if (qualified->local_name == "read_response_for") return "__nebula_rt_http_read_response_for";
      if (qualified->local_name == "response_header") return views("nebula::rt::http_response_header");
    }
  }

  switch (classify_runtime_async_call(call)) {
  case RuntimeAsyncCallKind::Spawn: return "nebula::rt::spawn";
  case RuntimeAsyncCallKind::JoinPair: return "nebula::rt::join_pair";
  case RuntimeAsyncCallKind::JoinThreaded: return "nebula::rt::join_threaded";
  case RuntimeAsyncCallKind::JoinScoped: return "nebula::rt::join_scoped";
  case RuntimeAsyncCallKind::Join: return "nebula::rt::join";
  case RuntimeAsyncCallKind::BlockOn: return "nebula::rt::block_on";
  case RuntimeAsyncCallKind::Timeout: return "nebula::rt::timeout";
  case RuntimeAsyncCallKind::None: break;
  }
  return std::nullopt;
}

} // namespace nebula::nir
