cmake_minimum_required(VERSION 3.20)

# Some Darwin linkers publish the Mach-O header even with no application
# exports. Compare complete symbol lists with a minimal executable built
# alongside the CLI, including every slice of a universal binary.
function(read_exports binary output)
  execute_process(
    COMMAND "${NM}" -arch all -gjU "${binary}"
    OUTPUT_VARIABLE symbols
    COMMAND_ERROR_IS_FATAL ANY
  )
  # Universal nm output prefixes each architecture heading with the path.
  string(REPLACE "${binary} (for architecture " "(for architecture " symbols "${symbols}")
  set(${output} "${symbols}" PARENT_SCOPE)
endfunction()

read_exports("${REFERENCE}" expected)
read_exports("${CLI}" actual)
if(expected MATCHES "(^|\n)_main(\n|$)")
  message(FATAL_ERROR "The reference executable exports its entry point")
endif()
if(NOT actual STREQUAL expected)
  message(FATAL_ERROR "CLI exports differ from the toolchain baseline.\nExpected:\n${expected}\nActual:\n${actual}")
endif()
