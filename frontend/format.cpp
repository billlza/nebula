#include "frontend/format.hpp"

#include "frontend/binary_operator.hpp"
#include "frontend/format_grouping.hpp"

#include <sstream>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {
namespace {

struct Formatter {
  explicit Formatter(std::string_view text) : source(text) {}
  std::string_view source;
  std::ostringstream out;
  int indent = 0;

  void line(const std::string& text = {}) {
    for (int i = 0; i < indent; ++i) out << "  ";
    out << text << "\n";
  }

  std::string format_type(const Type& ty) {
    if (ty.callable_ret) {
      std::ostringstream s;
      s << (ty.is_unsafe_callable ? "UnsafeFn(" : "Fn(");
      for (std::size_t i = 0; i < ty.callable_params.size(); ++i) {
        if (i) s << ", ";
        s << format_type(ty.callable_params[i]);
      }
      s << ") -> " << format_type(*ty.callable_ret);
      return s.str();
    }
    std::string out_ty = ty.name;
    if (!ty.args.empty()) {
      out_ty += "<";
      for (std::size_t i = 0; i < ty.args.size(); ++i) {
        if (i) out_ty += ", ";
        out_ty += format_type(ty.args[i]);
      }
      out_ty += ">";
    }
    return out_ty;
  }

  std::string postfix_operand(const Expr& expr) {
    auto text = format_expr(expr);
    // A postfix operator binds more tightly than a prefix operator.
    if (formatting::is_prefix(expr)) return "(" + text + ")";
    return text;
  }

  std::string format_binary(const Expr::Binary& root) {
    // Walk equal-precedence left operands once. Right operands retain their
    // own grouping even for arithmetic that appears associative.
    const int precedence = binary_syntax(root.op).precedence;
    const auto* current = &root;
    std::vector<const Expr::Binary*> pending;
    while (const auto* left = std::get_if<Expr::Binary>(&current->lhs->node)) {
      if (binary_syntax(left->op).precedence != precedence) break;
      pending.push_back(current);
      current = left;
    }
    std::string text = "(";
    text += format_expr(*current->lhs);
    for (;;) {
      text += ' ';
      text += token_kind_name(binary_syntax(current->op).token);
      text += ' ';
      text += format_expr(*current->rhs);
      if (pending.empty()) break;
      current = pending.back();
      pending.pop_back();
    }
    text += ')';
    return text;
  }

  std::string format_call(std::string callee, const std::vector<ExprPtr>& args) {
    callee += '(';
    for (std::size_t i = 0; i < args.size(); ++i) {
      if (i) callee += ", ";
      callee += format_expr(*args[i]);
    }
    callee += ')';
    return callee;
  }

  std::string format_expr(const Expr& expr) {
    return std::visit(
        [&](auto&& n) -> std::string {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Expr::IntLit>) {
            return std::to_string(n.value);
          } else if constexpr (std::is_same_v<N, Expr::FloatLit> ||
                               std::is_same_v<N, Expr::StringLit>) {
            return std::string(source.substr(expr.span.start.offset,
                                             expr.span.end.offset - expr.span.start.offset));
          } else if constexpr (std::is_same_v<N, Expr::BoolLit>) {
            return n.value ? "true" : "false";
          } else if constexpr (std::is_same_v<N, Expr::Name>) {
            return n.ident;
          } else if constexpr (std::is_same_v<N, Expr::Field>) {
            return postfix_operand(*n.base) + "." + n.field;
          } else if constexpr (std::is_same_v<N, Expr::Call>) {
            return format_call(n.callee, n.args);
          } else if constexpr (std::is_same_v<N, Expr::MethodCall>) {
            return format_call(postfix_operand(*n.base) + "." + n.method, n.args);
          } else if constexpr (std::is_same_v<N, Expr::Binary>) {
            return format_binary(n);
          } else if constexpr (std::is_same_v<N, Expr::Unary>) {
            return "!" + format_expr(*n.inner);
          } else if constexpr (std::is_same_v<N, Expr::Prefix>) {
            std::string kw = "heap";
            switch (n.kind) {
            case Expr::PrefixKind::Shared: kw = "shared"; break;
            case Expr::PrefixKind::Unique: kw = "unique"; break;
            case Expr::PrefixKind::Heap: kw = "heap"; break;
            case Expr::PrefixKind::Promote: kw = "promote"; break;
            }
            return kw + " " + format_expr(*n.inner);
          } else if constexpr (std::is_same_v<N, Expr::Await>) {
            return "await " + format_expr(*n.inner);
          } else if constexpr (std::is_same_v<N, Expr::Try>) {
            return postfix_operand(*n.inner) + "?";
          } else {
            static_assert(std::is_same_v<N, Expr::Match>, "unhandled formatter expression");
            std::ostringstream s;
            s << "match " << format_expr(*n.subject) << " { ";
            for (std::size_t i = 0; i < n.arms.size(); ++i) {
              if (i) s << ", ";
              s << format_pattern(n.arms[i]->pattern) << " => " << format_expr(*n.arms[i]->value);
            }
            s << " }";
            return s.str();
          }
        },
        expr.node);
  }

  std::string format_struct_binding_field(const StructBindingField& field) {
    if (field.skip) return field.field_name + ": _";
    if (field.binding_name.has_value() && *field.binding_name != field.field_name) {
      return field.field_name + ": " + *field.binding_name;
    }
    return field.field_name;
  }

  std::string format_pattern(const Pattern& pattern) {
    return std::visit(
        [&](auto&& n) -> std::string {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Pattern::Wildcard>) {
            return "_";
          } else if constexpr (std::is_same_v<N, Pattern::BoolLit>) {
            return n.value ? "true" : "false";
          } else {
            static_assert(std::is_same_v<N, Pattern::Variant>, "unhandled formatter pattern");
            std::string out = n.name;
            if (n.payload.has_value()) {
              out += "(";
              std::visit(
                  [&](auto&& payload) {
                    using P = std::decay_t<decltype(payload)>;
                    if constexpr (std::is_same_v<P, Pattern::Variant::EmptyPayload>) {
                    } else if constexpr (std::is_same_v<P, Pattern::Variant::BindingPayload>) {
                      out += payload.name;
                    } else if constexpr (std::is_same_v<P, Pattern::Variant::WildcardPayload>) {
                      out += "_";
                    } else {
                      static_assert(std::is_same_v<P, Pattern::Variant::StructPayload>);
                      out += "{ ";
                      for (std::size_t i = 0; i < payload.fields.size(); ++i) {
                        if (i) out += ", ";
                        out += format_struct_binding_field(payload.fields[i]);
                      }
                      out += " }";
                    }
                  },
                  *n.payload);
              out += ")";
            }
            return out;
          }
        },
        pattern.node);
  }

  void format_block(const Block& block) {
    line("{");
    indent += 1;
    for (std::size_t i = 0; i < block.stmts.size(); ++i) {
      const bool group_next =
          i + 1 < block.stmts.size() && formatting::starts_with_group(block.stmts[i + 1]);
      format_stmt(block.stmts[i], group_next);
    }
    indent -= 1;
    line("}");
  }

  std::string format_ui_prop(const UiProp& prop) {
    return prop.name + " = " + format_expr(*prop.value);
  }

  void format_ui_nodes(const std::vector<UiNode>& nodes) {
    line("{");
    indent += 1;
    for (const auto& node : nodes) format_ui_node(node);
    indent -= 1;
    line("}");
  }

  void format_ui_node(const UiNode& node) {
    std::visit(
        [&](auto&& n) {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, UiNode::View>) {
            std::ostringstream header;
            header << "view " << n.component << "(";
            for (std::size_t i = 0; i < n.props.size(); ++i) {
              if (i) header << ", ";
              header << format_ui_prop(n.props[i]);
            }
            header << ")";
            if (n.children.empty()) {
              line(header.str());
            } else {
              line(header.str() + " ");
              format_ui_nodes(n.children);
            }
          } else if constexpr (std::is_same_v<N, UiNode::If>) {
            line("if " + format_expr(*n.cond) + " ");
            format_ui_nodes(n.then_children);
          } else {
            static_assert(std::is_same_v<N, UiNode::For>, "unhandled formatter UI node");
            line("for " + n.var + " in " + format_expr(*n.iterable) + " ");
            format_ui_nodes(n.body);
          }
        },
        node.node);
  }

  void format_ui(const Ui& ui) {
    for (const auto& ann : ui.annotations) line("@" + ann);
    std::ostringstream sig;
    sig << "ui " << ui.name << "(";
    for (std::size_t i = 0; i < ui.params.size(); ++i) {
      if (i) sig << ", ";
      if (ui.params[i].is_ref) sig << "ref ";
      sig << ui.params[i].name << ": " << format_type(ui.params[i].type);
    }
    sig << ")";
    line(sig.str() + " ");
    format_ui_nodes(ui.body);
  }

  void format_stmt(const Stmt& stmt, bool group_next) {
    const auto statement_value = [&](const Expr& expr) {
      auto text = format_expr(expr);
      if (group_next && formatting::can_take_arguments(expr)) return "(" + text + ")";
      return text;
    };
    for (const auto& ann : stmt.annotations) line("@" + ann);
    std::visit(
        [&](auto&& n) {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Stmt::Let>) {
            line("let " + n.name + " = " + statement_value(*n.value));
          } else if constexpr (std::is_same_v<N, Stmt::LetStruct>) {
            std::ostringstream binding;
            binding << "let { ";
            for (std::size_t i = 0; i < n.fields.size(); ++i) {
              if (i) binding << ", ";
              binding << format_struct_binding_field(n.fields[i]);
            }
            binding << " } = " << statement_value(*n.value);
            line(binding.str());
          } else if constexpr (std::is_same_v<N, Stmt::Return>) {
            line("return " + statement_value(*n.value));
          } else if constexpr (std::is_same_v<N, Stmt::ExprStmt>) {
            auto text = statement_value(*n.expr);
            // A leading match at statement scope introduces block arms.
            if (text.starts_with("match ")) text = "(" + text + ")";
            line(text);
          } else if constexpr (std::is_same_v<N, Stmt::AssignVar>) {
            line(n.name + " = " + statement_value(*n.value));
          } else if constexpr (std::is_same_v<N, Stmt::AssignField>) {
            line(n.base + "." + n.field + " = " + statement_value(*n.value));
          } else if constexpr (std::is_same_v<N, Stmt::Region>) {
            line("region " + n.name + " ");
            format_block(n.body);
          } else if constexpr (std::is_same_v<N, Stmt::Unsafe>) {
            line("unsafe ");
            format_block(n.body);
          } else if constexpr (std::is_same_v<N, Stmt::If>) {
            line("if " + format_expr(*n.cond) + " ");
            format_block(n.then_body);
            if (n.else_body.has_value()) {
              line("else ");
              format_block(*n.else_body);
            }
          } else if constexpr (std::is_same_v<N, Stmt::For>) {
            line("for " + n.var + " in " + format_expr(*n.start) + " .. " + format_expr(*n.end) +
                 " ");
            format_block(n.body);
          } else if constexpr (std::is_same_v<N, Stmt::While>) {
            line("while " + format_expr(*n.cond) + " ");
            format_block(n.body);
          } else if constexpr (std::is_same_v<N, Stmt::Break>) {
            line("break");
          } else if constexpr (std::is_same_v<N, Stmt::Continue>) {
            line("continue");
          } else {
            static_assert(std::is_same_v<N, Stmt::Match>, "unhandled formatter statement");
            line("match " + format_expr(*n.subject) + " {");
            indent += 1;
            for (const auto& arm : n.arms) {
              line(format_pattern(arm.pattern) + " => ");
              format_block(arm.body);
            }
            indent -= 1;
            line("}");
          }
        },
        stmt.node);
  }

  void format_item(const Item& item) {
    std::visit(
        [&](auto&& n) {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Function>) {
            for (const auto& ann : n.annotations) line("@" + ann);
            std::ostringstream sig;
            if (n.is_extern) sig << "extern ";
            if (n.is_async) sig << "async ";
            sig << "fn " << n.name;
            if (!n.type_params.empty()) {
              sig << "<";
              for (std::size_t i = 0; i < n.type_params.size(); ++i) {
                if (i) sig << ", ";
                sig << n.type_params[i];
              }
              sig << ">";
            }
            sig << "(";
            for (std::size_t i = 0; i < n.params.size(); ++i) {
              if (i) sig << ", ";
              if (n.params[i].is_ref) sig << "ref ";
              sig << n.params[i].name << ": " << format_type(n.params[i].type);
            }
            sig << ")";
            if (n.return_type.has_value()) sig << " -> " << format_type(*n.return_type);
            if (n.is_extern) {
              line(sig.str());
            } else if (n.body.has_value()) {
              line(sig.str() + " ");
              format_block(*n.body);
            }
          } else if constexpr (std::is_same_v<N, Struct>) {
            for (const auto& ann : n.annotations) line("@" + ann);
            std::string header = "struct " + n.name;
            if (!n.type_params.empty()) {
              header += "<";
              for (std::size_t i = 0; i < n.type_params.size(); ++i) {
                if (i) header += ", ";
                header += n.type_params[i];
              }
              header += ">";
            }
            line(header + " {");
            indent += 1;
            for (const auto& field : n.fields) {
              line(field.name + ": " + format_type(field.type));
            }
            indent -= 1;
            line("}");
          } else if constexpr (std::is_same_v<N, Enum>) {
            const auto& en = n;
            for (const auto& ann : en.annotations) line("@" + ann);
            std::string header = "enum " + en.name;
            if (!en.type_params.empty()) {
              header += "<";
              for (std::size_t i = 0; i < en.type_params.size(); ++i) {
                if (i) header += ", ";
                header += en.type_params[i];
              }
              header += ">";
            }
            line(header + " {");
            indent += 1;
            for (const Variant& variant : en.variants) {
              line(variant.name + "(" + format_type(variant.payload) + ")");
            }
            indent -= 1;
            line("}");
          } else {
            static_assert(std::is_same_v<N, Ui>, "unhandled formatter item");
            format_ui(n);
          }
        },
        item.node);
  }

  std::string format_program(const Program& program) {
    if (program.module_name.has_value()) line("module " + *program.module_name);
    for (const auto& imp : program.imports) line("import " + imp);
    if ((program.module_name.has_value() || !program.imports.empty()) && !program.items.empty()) line();
    for (std::size_t i = 0; i < program.items.size(); ++i) {
      format_item(program.items[i]);
      if (i + 1 < program.items.size()) line();
    }
    return std::move(out).str();
  }
};

} // namespace

std::string render_program(const Program &program, std::string_view source) {
  return Formatter(source).format_program(program);
}

} // namespace nebula::frontend
