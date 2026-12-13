#pragma once

#include "frontend/lexer.hpp"
#include "frontend/parser.hpp"
#include "frontend/typecheck.hpp"

#include <cstddef>
#include <stdexcept>
#include <utility>
#include <vector>

// A closed source graph owns its text and the syntax parsed from those
// exact bytes. Consumers cannot edit a file while retaining stale syntax.
class ProjectSources {
public:
  ProjectSources() = default;

  ProjectSources(std::vector<nebula::frontend::SourceFile> files,
                 std::vector<nebula::frontend::Program> programs)
      : files_(std::move(files)), programs_(std::move(programs)) {
    if (files_.size() != programs_.size())
      throw std::logic_error("incomplete project syntax");
  }

  [[nodiscard]] const auto &files() const noexcept { return files_; }

  // A subsequent independent stage can still parse the immutable files.
  [[nodiscard]] auto take_programs() noexcept { return std::exchange(programs_, {}); }

private:
  std::vector<nebula::frontend::SourceFile> files_;
  std::vector<nebula::frontend::Program> programs_;
};

namespace nebula::cli {

// Keep syntax alive for the borrowed CompilationUnit pointers. Drop it
// before lowering the typed result or running the rest of the pipeline.
inline frontend::TypecheckUnitsResult
typecheck_sources(const std::vector<frontend::SourceFile> &sources,
                  std::vector<frontend::Program> programs, bool warnings_as_errors) {
  if (programs.empty()) {
    programs.reserve(sources.size());
    for (const auto &source : sources) {
      frontend::Lexer lex(source.text, source.path);
      programs.push_back(frontend::Parser(lex.lex_all()).parse_program());
    }
  }

  std::vector<frontend::CompilationUnit> units;
  units.reserve(sources.size());
  for (std::size_t i = 0; i < sources.size(); ++i) {
    const auto &source = sources[i];
    auto &program = programs.at(i);
    if (!source.package_name.empty())
      program.package_name = source.package_name;
    if (!source.module_name.empty() && !program.module_name)
      program.module_name = source.module_name;
    units.push_back({&program, source.package_name, source.path, source.resolved_imports});
  }

  frontend::TypecheckOptions options;
  options.warnings_as_errors = warnings_as_errors;
  return frontend::typecheck(units, options);
}

} // namespace nebula::cli
