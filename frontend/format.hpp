#pragma once

#include "frontend/ast.hpp"

#include <string>
#include <string_view>

namespace nebula::frontend {

// Shared by the source formatter and language server signature display.
[[nodiscard]] std::string render_source_type(const Type &ty);

[[nodiscard]] std::string render_struct_signature(const Struct &st);

[[nodiscard]] std::string render_function_signature(const Function &fn);

// Render a parsed program before the CLI reattaches comments. Literal spans
// refer to the original source, including its exact escapes and float spelling.
[[nodiscard]] std::string render_program(const Program &program, std::string_view source);

// Compare parsed syntax, including all names, modifiers, literal values and
// operand grouping. Source coordinates and comments do not participate.
[[nodiscard]] bool same_program_syntax(const Program &a, const Program &b);

} // namespace nebula::frontend
