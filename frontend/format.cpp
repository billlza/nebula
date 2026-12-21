#include "frontend/format.hpp"

#include "frontend/binary_operator.hpp"
#include "frontend/format_grouping.hpp"
#include "frontend/format_pattern.hpp"

#include <sstream>
#include <type_traits>
#include <utility>
#include <variant>
#include <vector>

namespace nebula::frontend {

static std::string format_parameters(const std::vector<std::string>& types,
                                     const std::vector<std::string>& lifetimes = {}) {
  std::string text;
  for (const auto& name : lifetimes) text += (text.empty() ? "<'" : ", '") + name;
  for (const auto& name : types) text += (text.empty() ? "<" : ", ") + name;
  if (!text.empty()) text += ">";
  return text;
}

std::string render_source_type(const Type& ty) {
  if (ty.callable_ret) {
    std::ostringstream s;
    s << (ty.is_unsafe_callable ? "UnsafeFn" : "Fn") << format_parameters({}, ty.lifetimes) << "(";
    for (std::size_t i = 0; i < ty.callable_params.size(); ++i) {
      if (i) s << ", ";
      if (ty.callable_params_ref.at(i)) s << "ref ";
      s << render_source_type(ty.callable_params[i]);
    }
    s << ") -> " << render_source_type(*ty.callable_ret);
    return s.str();
  }
  std::string out = ty.name;
  if (!ty.args.empty() || !ty.lifetimes.empty()) {
    bool first = true;
    const auto add = [&](const std::string& argument) {
      out += first ? "<" : ", ";
      first = false;
      out += argument;
    };
    for (const auto& lifetime : ty.lifetimes) add("'" + lifetime);
    for (const auto& arg : ty.args) add(render_source_type(arg));
    out += ">";
  }
  return out;
}

std::string render_struct_signature(const Struct& st) {
  return "struct " + st.name + format_parameters(st.type_params, st.lifetimes);
}

static const char* ref_prefix(bool shared) { return shared ? "ref shared " : "ref "; }

std::string render_function_signature(const Function& fn) {
  std::ostringstream sig;
  if (fn.is_extern) sig << "extern ";
  if (fn.is_async) sig << "async ";
  sig << (fn.name.empty() ? "fn" : "fn ") << fn.name;
  if (!fn.capture_specs.empty()) {
    sig << "[";
    for (std::size_t i = 0; i < fn.capture_specs.size(); ++i) {
      const auto& capture = fn.capture_specs[i];
      if (i) sig << ", ";
      if (is_capture_loan(capture.mode)) sig << ref_prefix(capture.mode == CaptureMode::Shared);
      else sig << (capture.mode == CaptureMode::Copy ? "copy " : "shared ");
      sig << capture.name;
    }
    sig << "]";
  }
  sig << format_parameters(fn.type_params, fn.lifetimes) << "(";
  for (std::size_t i = 0; i < fn.params.size(); ++i) {
    if (i) sig << ", ";
    if (fn.params[i].is_ref) sig << ref_prefix(fn.params[i].shared);
    if (!fn.params[i].lifetime.empty()) sig << "'" << fn.params[i].lifetime << " ";
    sig << fn.params[i].name << ": " << render_source_type(fn.params[i].type);
  }
  sig << ")";
  if (fn.return_type) {
    sig << " -> ";
    if (fn.returns_ref) sig << ref_prefix(fn.returns_shared);
    if (!fn.result_lifetime.empty()) sig << "'" << fn.result_lifetime << " ";
    sig << render_source_type(*fn.return_type);
  }
  for (std::size_t i = 0; i < fn.constraints.size(); ++i) {
    const auto& bound = fn.constraints[i];
    sig << (i ? ", " : " where ") << bound.parameter << ": " << render_source_type(bound.interface_type);
  }
  bool first = fn.constraints.empty();
  for (const auto& edge : fn.outlives) {
    sig << (first ? " where '" : ", '") << edge.longer << ": '" << edge.shorter;
    first = false;
  }
  return sig.str();
}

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

  std::string format_match_head(const Pattern& pattern, const ExprPtr& guard) {
    auto text = formatting::format_pattern(pattern);
    if (guard) text += " if " + format_expr(*guard);
    return text + " => ";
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
          } else if constexpr (std::is_same_v<N, Expr::Closure>) {
            Formatter body(source);
            body.indent = indent;
            body.format_function(*n.function);
            auto rendered = body.out.str();
            rendered.pop_back(); // format_function terminates its last line.
            return rendered.substr(static_cast<std::size_t>(indent) * 2);
          } else if constexpr (std::is_same_v<N, Expr::Call>) {
            auto name = n.interface_type ? render_source_type(*n.interface_type) + "." + n.callee : n.callee;
            return format_call(std::move(name), n.args);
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
              const auto& arm = *n.arms[i];
              s << format_match_head(arm.pattern, arm.guard) << format_expr(*arm.value);
            }
            s << " }";
            return s.str();
          }
        },
        expr.node);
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
      sig << ui.params[i].name << ": " << render_source_type(ui.params[i].type);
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
            line(std::string("let ") + (n.is_ref ? ref_prefix(n.shared) : "") + n.name + " = " +
                 statement_value(*n.value));
          } else if constexpr (std::is_same_v<N, Stmt::LetStruct>) {
            line("let " + formatting::format_pattern(n.pattern) + " = " + statement_value(*n.value));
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
              line(format_match_head(arm.pattern, arm.guard));
              format_block(arm.body);
            }
            indent -= 1;
            line("}");
          }
        },
        stmt.node);
  }

  void format_function(const Function& fn) {
    for (const auto& ann : fn.annotations) line("@" + ann);
    const auto sig = render_function_signature(fn);
    if (fn.body) {
      line(sig + " ");
      format_block(*fn.body);
    } else {
      line(sig);
    }
  }

  void format_item(const Item& item) {
    std::visit(
        [&](auto&& n) {
          using N = std::decay_t<decltype(n)>;
          if constexpr (std::is_same_v<N, Function>) {
            format_function(n);
          } else if constexpr (std::is_same_v<N, Interface> || std::is_same_v<N, Implementation>) {
            for (const auto& ann : n.annotations) line("@" + ann);
            if constexpr (std::is_same_v<N, Interface>) {
              line("interface " + n.name + format_parameters(n.type_params) + " {");
              ++indent;
              for (const auto& fn : n.requirements) format_function(fn);
            } else {
              line("impl " + render_source_type(n.interface_type) + " {");
              ++indent;
              for (const auto& fn : n.methods) format_function(fn);
            }
            --indent;
            line("}");
          } else if constexpr (std::is_same_v<N, Struct> || std::is_same_v<N, Enum>) {
            for (const auto& ann : n.annotations) line("@" + ann);
            if constexpr (std::is_same_v<N, Struct>) line(render_struct_signature(n) + " {");
            else line("enum " + n.name + format_parameters(n.type_params) + " {");
            indent += 1;
            if constexpr (std::is_same_v<N, Struct>) {
              for (const auto& field : n.fields) {
                std::string text;
                if (!field.lifetime.empty() || !field.self_path.empty()) text = ref_prefix(field.shared);
                if (!field.lifetime.empty()) text += "'" + field.lifetime + " ";
                text += field.name + ": " + render_source_type(field.type);
                if (!field.self_path.empty()) text += " = self." + field.self_path;
                line(text);
              }
            } else {
              for (const auto& variant : n.variants)
                line(variant.name + "(" + render_source_type(variant.payload) + ")");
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
