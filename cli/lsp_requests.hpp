#pragma once

#include "cli/json.hpp"
#include <limits>
#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace nebula::cli::lsp {

struct LspRequest {
  json::Value root;
  std::string method;
};

struct LspRequestParseResult {
  std::optional<LspRequest> request;
  int error_code = 0;
  std::string error_message;
  std::string id_json = "null";
};

struct LspTextChange {
  bool full_document = true;
  int start_line = 0;
  int start_character = 0;
  int end_line = 0;
  int end_character = 0;
  std::string text;
};

inline LspRequestParseResult parse_lsp_request(const std::string& body) {
  json::ParseError error;
  auto root = json::parse(body, &error);
  if (!root.has_value()) {
    return {std::nullopt, -32700, "parse error: " + error.message, "null"};
  }
  if (!root->is_object()) {
    return {std::nullopt, -32600, "invalid request: root must be a JSON object", "null"};
  }

  LspRequest request;
  request.root = std::move(*root);
  const auto version = json::string_at(request.root, {"jsonrpc"});
  const json::Value* id = json::object_get(request.root, "id");
  const std::string id_json = id != nullptr ? json::render_compact(*id) : "null";
  if (!version.has_value() || *version != "2.0") {
    return {std::nullopt, -32600, "invalid request: jsonrpc must be \"2.0\"", id_json};
  }
  const auto method = json::string_at(request.root, {"method"});
  if (!method.has_value()) {
    return {std::nullopt, -32600, "invalid request: method must be a JSON string", id_json};
  }
  request.method = *method;
  return {std::move(request), 0, {}, id_json};
}

inline const json::Value* lsp_request_id(const LspRequest& request) {
  return json::object_get(request.root, "id");
}

inline std::optional<std::string> lsp_request_uri(const LspRequest& request) {
  auto uri = json::string_at(request.root, {"params", "textDocument", "uri"});
  if (uri.has_value()) return uri;
  return json::string_at(request.root, {"params", "uri"});
}

inline std::optional<std::string> lsp_request_open_text(const LspRequest& request) {
  auto text = json::string_at(request.root, {"params", "textDocument", "text"});
  if (text.has_value()) return text;
  return json::string_at(request.root, {"params", "text"});
}

inline std::vector<LspTextChange> lsp_request_content_changes(const LspRequest& request) {
  std::vector<LspTextChange> out;
  const json::Value* changes = json::value_at(request.root, {"params", "contentChanges"});
  if (changes == nullptr || !changes->is_array()) {
    if (auto text = json::string_at(request.root, {"params", "text"}); text.has_value()) {
      out.push_back(LspTextChange{true, 0, 0, 0, 0, *text});
    }
    return out;
  }

  for (const auto& change : *changes->as_array()) {
    if (!change.is_object()) return {};
    const auto text = json::string_at(change, {"text"});
    if (!text.has_value()) return {};
    const auto start_line = json::int_at(change, {"range", "start", "line"});
    const auto start_character = json::int_at(change, {"range", "start", "character"});
    const auto end_line = json::int_at(change, {"range", "end", "line"});
    const auto end_character = json::int_at(change, {"range", "end", "character"});
    if (start_line.has_value() || start_character.has_value() || end_line.has_value() || end_character.has_value()) {
      if (!start_line.has_value() || !start_character.has_value() || !end_line.has_value() ||
          !end_character.has_value()) {
        return {};
      }
      if (*start_line < std::numeric_limits<int>::min() || *start_line > std::numeric_limits<int>::max() ||
          *start_character < std::numeric_limits<int>::min() ||
          *start_character > std::numeric_limits<int>::max() ||
          *end_line < std::numeric_limits<int>::min() || *end_line > std::numeric_limits<int>::max() ||
          *end_character < std::numeric_limits<int>::min() ||
          *end_character > std::numeric_limits<int>::max()) {
        return {};
      }
      out.push_back(LspTextChange{false,
                                  static_cast<int>(*start_line),
                                  static_cast<int>(*start_character),
                                  static_cast<int>(*end_line),
                                  static_cast<int>(*end_character),
                                  *text});
      continue;
    }
    out.push_back(LspTextChange{true, 0, 0, 0, 0, *text});
  }
  return out;
}

inline std::optional<int> lsp_request_line(const LspRequest& request) {
  auto line = json::int_at(request.root, {"params", "position", "line"});
  if (!line.has_value()) return std::nullopt;
  if (*line < std::numeric_limits<int>::min() || *line > std::numeric_limits<int>::max()) {
    return std::nullopt;
  }
  return static_cast<int>(*line);
}

inline std::optional<int> lsp_request_character(const LspRequest& request) {
  auto character = json::int_at(request.root, {"params", "position", "character"});
  if (!character.has_value()) return std::nullopt;
  if (*character < std::numeric_limits<int>::min() || *character > std::numeric_limits<int>::max()) {
    return std::nullopt;
  }
  return static_cast<int>(*character);
}

struct LspRequestedRange {
  int start_line = 0;
  int start_character = 0;
  int end_line = 0;
  int end_character = 0;
};

inline std::optional<LspRequestedRange> lsp_request_range(const LspRequest& request) {
  const auto start_line = json::int_at(request.root, {"params", "range", "start", "line"});
  const auto start_character =
      json::int_at(request.root, {"params", "range", "start", "character"});
  const auto end_line = json::int_at(request.root, {"params", "range", "end", "line"});
  const auto end_character =
      json::int_at(request.root, {"params", "range", "end", "character"});
  if (!start_line.has_value() && !start_character.has_value() && !end_line.has_value() &&
      !end_character.has_value()) {
    return std::nullopt;
  }
  if (!start_line.has_value() || !start_character.has_value() || !end_line.has_value() ||
      !end_character.has_value()) {
    return std::nullopt;
  }
  return LspRequestedRange{
      static_cast<int>(*start_line),
      static_cast<int>(*start_character),
      static_cast<int>(*end_line),
      static_cast<int>(*end_character),
  };
}

inline std::vector<std::string> lsp_request_code_action_only(const LspRequest& request) {
  std::vector<std::string> out;
  const auto* only = json::value_at(request.root, {"params", "context", "only"});
  if (only == nullptr || !only->is_array()) return out;
  for (const auto& item : *only->as_array()) {
    if (!item.is_string()) continue;
    out.push_back(*item.as_string());
  }
  return out;
}

inline std::optional<std::string> lsp_request_query(const LspRequest& request) {
  return json::string_at(request.root, {"params", "query"});
}

inline std::optional<std::string> lsp_request_new_name(const LspRequest& request) {
  return json::string_at(request.root, {"params", "newName"});
}

} // namespace nebula::cli::lsp
