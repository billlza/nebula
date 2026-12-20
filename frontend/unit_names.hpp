#pragma once

#include "frontend/typecheck.hpp"

#include <algorithm>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nebula::frontend::units {

struct ImportRef {
  std::string package_name;
  std::string module_name;
};

struct UnitInfo {
  const Program *ast = nullptr;
  std::string package_name;
  std::string module_name;
  std::string source_path;
  std::vector<ImportRef> imports;
};

inline std::optional<ImportRef> parse_import_ref(std::string_view import_name,
                                                 const std::string &default_package) {
  const std::size_t sep = import_name.find("::");
  if (sep == std::string::npos) {
    if (import_name.empty())
      return std::nullopt;
    return ImportRef{default_package, std::string(import_name)};
  }
  const std::string package_name(import_name.substr(0, sep));
  const std::string module_name(import_name.substr(sep + 2));
  if (package_name.empty() || module_name.empty())
    return std::nullopt;
  return ImportRef{package_name, module_name};
}

inline UnitInfo build_unit_info(const CompilationUnit &unit) {
  UnitInfo info;
  if (unit.program == nullptr)
    return info;
  info.ast = unit.program;
  info.package_name = !unit.package_name.empty()
                        ? unit.package_name
                        : unit.program->package_name.value_or(std::string{});
  info.module_name = unit.program->module_name.value_or(std::string{});
  info.source_path = unit.source_path;

  const auto &import_specs =
    unit.resolved_imports.empty() ? unit.program->imports : unit.resolved_imports;
  info.imports.reserve(import_specs.size());
  for (const auto &import_name : import_specs) {
    auto parsed = parse_import_ref(import_name, info.package_name);
    if (parsed.has_value())
      info.imports.push_back(std::move(*parsed));
  }
  return info;
}

inline QualifiedName qualify(const UnitInfo &unit, std::string local_name) {
  QualifiedName name;
  name.package_name = unit.package_name;
  name.module_name = unit.module_name;
  name.local_name = std::move(local_name);
  return name;
}

inline QualifiedName qualify(const QualifiedName &base, std::string local_name) {
  QualifiedName name = base;
  name.local_name = std::move(local_name);
  return name;
}

inline std::string describe_symbol(const QualifiedName &name) { return name.display_name(); }

inline bool is_visible_in_unit(const UnitInfo &unit, const QualifiedName &name) {
  if (name.package_name == unit.package_name && name.module_name == unit.module_name)
    return true;
  return std::any_of(unit.imports.begin(), unit.imports.end(), [&](const ImportRef &import_ref) {
    return import_ref.package_name == name.package_name &&
           import_ref.module_name == name.module_name;
  });
}

} // namespace nebula::frontend::units
