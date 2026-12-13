cmake_minimum_required(VERSION 3.20)

if(NOT WIN32)
  message(FATAL_ERROR "Windows runtime dependency resolution requires a Windows host")
endif()
if(POLICY CMP0207)
  # Normalize mixed Windows separators before matching resolved system paths.
  cmake_policy(SET CMP0207 NEW)
endif()

find_program(NEBULA_OBJDUMP NAMES llvm-objdump objdump REQUIRED)
set(CMAKE_GET_RUNTIME_DEPENDENCIES_PLATFORM "windows+pe")
set(CMAKE_GET_RUNTIME_DEPENDENCIES_TOOL "objdump")
set(CMAKE_GET_RUNTIME_DEPENDENCIES_COMMAND "${NEBULA_OBJDUMP}")
file(TO_CMAKE_PATH "$ENV{PATH}" search_dirs)

# API sets are provided by Windows. CMake reports missing non-system imports
# and conflicting DLL names as errors, including transitive dependencies.
file(GET_RUNTIME_DEPENDENCIES
  EXECUTABLES "${NEBULA_BINARY}"
  DIRECTORIES ${search_dirs}
  RESOLVED_DEPENDENCIES_VAR runtime_dlls
  PRE_EXCLUDE_REGEXES "^(api|ext)-ms-"
  POST_EXCLUDE_REGEXES "[/\\\\][Ss][Yy][Ss][Tt][Ee][Mm]32[/\\\\]"
)
list(SORT runtime_dlls)
list(JOIN runtime_dlls "\n" library_paths)
file(WRITE "${NEBULA_OUTPUT}" "${library_paths}\n")
