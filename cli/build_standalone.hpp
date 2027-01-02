#pragma once

#include "cli/project.hpp"

CliCommandResult build_standalone(const LoadedCompileInput &loaded,
                                  const nebula::nir::Program &program,
                                  const nebula::passes::RepOwnerResult &owners,
                                  const fs::path &output, const CliOptions &options);
