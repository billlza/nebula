cmake_minimum_required(VERSION 3.20)

file(STRINGS "${CMAKE_CURRENT_SOURCE_DIR}/VERSION" NEBULA_VERSION LIMIT_COUNT 1)
string(STRIP "${NEBULA_VERSION}" NEBULA_VERSION)
if(NOT NEBULA_VERSION MATCHES "^([0-9]+\\.[0-9]+\\.[0-9]+)(-[0-9A-Za-z.-]+)?$")
  message(FATAL_ERROR "VERSION must be a semantic version like 1.0.0 or 1.1.0-dev")
endif()
set(NEBULA_PROJECT_VERSION "${CMAKE_MATCH_1}")

project(nebula VERSION ${NEBULA_PROJECT_VERSION} LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
option(NEBULA_STRICT "Enable strict compiler warnings" OFF)
option(NEBULA_WERROR "Treat warnings as errors (for strict CI/release gates)" OFF)

# Provenance validation hashes the compiler, its direct tools, generated
# artifacts, and protected inputs repeatedly by design. Keep the small,
# deterministic digest translation unit optimized in diagnostic builds so
# fail-closed validation remains usable without weakening any check. Release,
# RelWithDebInfo, and MinSizeRel retain their own optimization policies.
# MSVC's Debug runtime checks conflict with /O2, so this targeted override is
# limited to GNU-style Clang/GCC frontends until an MSVC lane proves an
# equivalent configuration.
if(CMAKE_CXX_COMPILER_ID MATCHES "Clang|GNU" AND NOT MSVC)
  if(CMAKE_CONFIGURATION_TYPES)
    set_source_files_properties(cli/artifact_digest.cpp cli/sha256_digest.cpp PROPERTIES
      COMPILE_OPTIONS "$<$<CONFIG:Debug>:-O2>"
    )
  elseif(CMAKE_BUILD_TYPE STREQUAL "" OR CMAKE_BUILD_TYPE STREQUAL "Debug")
    set_source_files_properties(cli/artifact_digest.cpp cli/sha256_digest.cpp PROPERTIES COMPILE_OPTIONS "-O2")
  endif()
endif()

include(CheckCXXSourceCompiles)
if(APPLE)
  check_cxx_source_compiles([=[
    #include <spawn.h>
    int main() {
      posix_spawnattr_t attributes{};
      return posix_spawnattr_setflags(
        &attributes, static_cast<short>(POSIX_SPAWN_CLOEXEC_DEFAULT));
    }
  ]=] NEBULA_HAVE_POSIX_SPAWN_CLOEXEC_DEFAULT)
  check_cxx_source_compiles([=[
    #include <spawn.h>
    int main() {
      posix_spawn_file_actions_t actions{};
      return posix_spawn_file_actions_addinherit_np(&actions, 0);
    }
  ]=] NEBULA_HAVE_POSIX_SPAWN_FILE_ACTIONS_ADDINHERIT_NP)
elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  check_cxx_source_compiles([=[
    #define _GNU_SOURCE 1
    #include <spawn.h>
    int main() {
      posix_spawn_file_actions_t actions{};
      return posix_spawn_file_actions_addclosefrom_np(&actions, 3);
    }
  ]=] NEBULA_HAVE_POSIX_SPAWN_FILE_ACTIONS_ADDCLOSEFROM_NP)
endif()
foreach(capability IN ITEMS
    NEBULA_HAVE_POSIX_SPAWN_CLOEXEC_DEFAULT
    NEBULA_HAVE_POSIX_SPAWN_FILE_ACTIONS_ADDINHERIT_NP
    NEBULA_HAVE_POSIX_SPAWN_FILE_ACTIONS_ADDCLOSEFROM_NP)
  if(NOT DEFINED ${capability})
    set(${capability} 0)
  endif()
endforeach()

set(NEBULA_CLI_SOURCES
  cli/main.cpp
  cli/parse.cpp
  cli/build_run.cpp
  cli/build_standalone.cpp
  codegen/x86_64/native.cpp
  codegen/wasm_backend.cpp
  cli/freestanding_object_system.cpp
  cli/local_registry_filesystem.cpp
  cli/local_registry_lock.cpp
  cli/local_registry_source_copy.cpp
  cli/local_registry_transaction.cpp
  cli/local_registry_tree.cpp
  cli/package_identity.cpp
  cli/project_fingerprints.cpp
  cli/project_git_dependencies.cpp
  cli/project_package_sources.cpp
  cli/project_path_identity.cpp
  cli/project_registry_access.cpp
  cli/project.cpp
  cli/tooling.cpp
  codegen/freestanding_cpp_emitter.cpp
  frontend/typecheck.cpp
  nir/lower.cpp
  nir/cfg_ir.cpp
  nir/cfg_dump.cpp
  passes/async_explain.cpp
  passes/borrow_xstmt.cpp
  passes/rep_owner_infer.cpp
  passes/epistemic_lint.cpp
)

add_executable(nebula
  cli/dispatch.cpp
  ${NEBULA_CLI_SOURCES}
)

# The standalone CLI has no plugin ABI. Keep its C++ symbols out of
# dyld's export table without changing libraries or user-built programs.
get_target_property(nebula_cli_exports nebula ENABLE_EXPORTS)
if(CMAKE_SYSTEM_NAME STREQUAL "Darwin" AND NOT nebula_cli_exports)
  include(CheckLinkerFlag)
  check_linker_flag(CXX "LINKER:-no_exported_symbols" NEBULA_HAVE_PRIVATE_CLI_LINK)
  if(NEBULA_HAVE_PRIVATE_CLI_LINK)
    set(nebula_private_cli ON)
    target_link_options(nebula PRIVATE "LINKER:-no_exported_symbols")
  endif()
endif()

include(cmake/StableBuildInput.cmake)
set(NEBULA_GENERATED_INCLUDE_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated/include")
set(NEBULA_GENERATED_STD_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated/std")
file(MAKE_DIRECTORY "${NEBULA_GENERATED_INCLUDE_DIR}")
file(MAKE_DIRECTORY "${NEBULA_GENERATED_STD_DIR}")
file(MAKE_DIRECTORY "${NEBULA_GENERATED_INCLUDE_DIR}/boot")
file(MAKE_DIRECTORY "${NEBULA_GENERATED_INCLUDE_DIR}/cli")
nebula_configure_header(
  "${CMAKE_CURRENT_SOURCE_DIR}/cli/host_process_capabilities.hpp.in"
  "${NEBULA_GENERATED_INCLUDE_DIR}/cli/host_process_capabilities.hpp"
)
set(NEBULA_PROTOCOL_ABI_MANIFEST
  "${CMAKE_CURRENT_SOURCE_DIR}/boot/uos-x86_64-limine-v1/contract.manifest"
)
include("${CMAKE_CURRENT_SOURCE_DIR}/boot/prepare_protocol_asset_snapshot.cmake")
nebula_prepare_protocol_asset_snapshot(
  PREFIX NEBULA_PROTOCOL_ABI
  MANIFEST "${NEBULA_PROTOCOL_ABI_MANIFEST}"
  SOURCE_ROOT "${CMAKE_CURRENT_SOURCE_DIR}"
  BINARY_ROOT "${CMAKE_CURRENT_BINARY_DIR}"
  SNAPSHOT_ROOT
    "${CMAKE_CURRENT_BINARY_DIR}/verified-inputs/boot/uos-x86_64-limine-v1"
  CONFIGURE_VALIDATOR_SOURCE
    "${CMAKE_CURRENT_SOURCE_DIR}/boot/protocol_abi_contract_configure_validator.cpp"
  INSTALL_VALIDATOR "$<TARGET_FILE:nebula-protocol-abi-validator>"
  INSTALL_VERIFY_TEMPLATE
    "${CMAKE_CURRENT_SOURCE_DIR}/boot/protocol_asset_install_verify.cmake.in"
)
nebula_configure_header(
  "${CMAKE_CURRENT_SOURCE_DIR}/boot/protocol_abi_identity.hpp.in"
  "${NEBULA_GENERATED_INCLUDE_DIR}/boot/protocol_abi_identity.hpp"
)
# Translation units must include staged headers from the include root (e.g.
# "cli/log_value.hpp"). Quoted sibling names find the source copy first and
# bypass dependency tracking when a source edit preserves its timestamp.
file(GLOB_RECURSE NEBULA_HEADER_FILES CONFIGURE_DEPENDS
  "${CMAKE_CURRENT_SOURCE_DIR}/boot/*.hpp"
  "${CMAKE_CURRENT_SOURCE_DIR}/cli/*.hpp"
  "${CMAKE_CURRENT_SOURCE_DIR}/codegen/*.hpp"
  "${CMAKE_CURRENT_SOURCE_DIR}/frontend/*.hpp"
  "${CMAKE_CURRENT_SOURCE_DIR}/nir/*.hpp"
  "${CMAKE_CURRENT_SOURCE_DIR}/passes/*.hpp"
  "${CMAKE_CURRENT_SOURCE_DIR}/runtime/*.hpp"
)
foreach(header IN LISTS NEBULA_HEADER_FILES)
  file(RELATIVE_PATH rel "${CMAKE_CURRENT_SOURCE_DIR}" "${header}")
  set(dst "${NEBULA_GENERATED_INCLUDE_DIR}/${rel}")
  get_filename_component(dst_dir "${dst}" DIRECTORY)
  file(MAKE_DIRECTORY "${dst_dir}")
  # Build-tree runtime/tool headers must be the exact bytes consumed by hosted
  # compilation. Absolute-path forwarding wrappers hide changes in the source
  # header from artifact provenance and make the build tree non-relocatable.
  nebula_copy_build_input("${header}" "${dst}")
endforeach()

add_custom_target(nebula-std-assets ALL
  COMMAND ${CMAKE_COMMAND} -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/SyncStandardLibrary.cmake"
  WORKING_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}"
  COMMENT "Sync bundled std sources into the build tree"
  VERBATIM
)

add_dependencies(nebula nebula-std-assets)

target_include_directories(nebula PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)

add_library(nebula-digests OBJECT
  cli/artifact_digest.cpp
  cli/sha256_digest.cpp
)
target_include_directories(nebula-digests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})

find_package(Threads REQUIRED)
add_library(nebula-cli-support STATIC
  $<TARGET_OBJECTS:nebula-digests>
  cli/artifact_metadata.cpp
  cli/atomic_file.cpp
  cli/benchmark_report.cpp
  cli/compiler_process.cpp
  cli/host_process.cpp
  cli/hosted_artifact_transaction.cpp
  cli/hosted_native_dependencies.cpp
  cli/hosted_object_workspace.cpp
  cli/hosted_tool_batch.cpp
  cli/hosted_tool_query.cpp
  cli/hosted_toolchain.cpp
  cli/freestanding_toolchain.cpp
  cli/json.cpp
  cli/json_render.cpp
  cli/log_value.cpp
  cli/path_security.cpp
  cli/pipeline_disk_cache.cpp
  cli/staged_file.cpp
  cli/termination_signal.cpp
  cli/tool_lookup.cpp
  cli/verified_executable_lease.cpp
)
if(WIN32)
  target_sources(nebula-cli-support PRIVATE
    cli/windows_object_identity.cpp
    cli/windows_private_security.cpp
  )
endif()
target_link_libraries(nebula-cli-support PUBLIC Threads::Threads)
target_include_directories(nebula-cli-support PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
if(WIN32)
  target_link_libraries(nebula-cli-support PUBLIC advapi32 bcrypt)
endif()

add_library(nebula-boot-contract STATIC
  boot/protocol_abi_contract.cpp
)
# Keep both validators' header search scoped to boot. Adding the source root
# for configure-time checks could let VERSION shadow <version> on macOS.
target_include_directories(nebula-boot-contract
  PUBLIC ${NEBULA_GENERATED_INCLUDE_DIR}
  PRIVATE "${NEBULA_GENERATED_INCLUDE_DIR}/boot"
)

add_executable(nebula-protocol-abi-validator
  boot/protocol_abi_contract_validator_main.cpp
)
target_include_directories(nebula-protocol-abi-validator PRIVATE "${NEBULA_GENERATED_INCLUDE_DIR}/boot")
target_link_libraries(nebula-protocol-abi-validator PRIVATE nebula-boot-contract)
target_link_options(nebula-protocol-abi-validator PRIVATE "${NEBULA_PROTOCOL_VALIDATOR_LINK_OPTION}")
add_dependencies(nebula nebula-protocol-abi-validator)

add_library(nebula-freestanding-support STATIC
  cli/elf_object.cpp
)
target_include_directories(nebula-freestanding-support PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
target_link_libraries(nebula-freestanding-support PUBLIC nebula-boot-contract)

add_library(nebula-freestanding-transaction STATIC
  cli/freestanding_object.cpp
)
target_include_directories(nebula-freestanding-transaction PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
target_link_libraries(nebula-freestanding-transaction PUBLIC
  nebula-cli-support
  nebula-freestanding-support
)

add_library(nebula-syntax STATIC
  frontend/format.cpp
  frontend/lexer.cpp
  frontend/parser.cpp
  frontend/parser_signatures.cpp
  frontend/syntax_equivalence.cpp
)
target_include_directories(nebula-syntax PUBLIC ${NEBULA_GENERATED_INCLUDE_DIR})

add_library(nebula-cpp-backend STATIC
  codegen/cpp_backend.cpp
  codegen/symbol_names.cpp
)
target_include_directories(nebula-cpp-backend PUBLIC ${NEBULA_GENERATED_INCLUDE_DIR})

add_library(nebula-nir-analysis STATIC
  nir/cfg.cpp
  passes/call_target_resolver.cpp
  passes/escape_analysis.cpp
  passes/dead_code_elim.cpp
)
target_include_directories(nebula-nir-analysis PUBLIC ${NEBULA_GENERATED_INCLUDE_DIR})

target_link_libraries(nebula PRIVATE
  nebula-syntax
  nebula-cpp-backend
  nebula-nir-analysis
  nebula-freestanding-transaction
)

target_compile_definitions(nebula PRIVATE
  NEBULA_VERSION="${NEBULA_VERSION}"
)

function(nebula_enable_project_warnings target)
if(NEBULA_STRICT)
  if(CMAKE_CXX_COMPILER_ID MATCHES "Clang|GNU")
    target_compile_options(${target} PRIVATE -Wall -Wextra -Wpedantic)
    if(NEBULA_WERROR)
      target_compile_options(${target} PRIVATE -Werror)
    endif()
  endif()
endif()
endfunction()

nebula_enable_project_warnings(nebula)
nebula_enable_project_warnings(nebula-syntax)
nebula_enable_project_warnings(nebula-cpp-backend)
nebula_enable_project_warnings(nebula-nir-analysis)
nebula_enable_project_warnings(nebula-digests)
nebula_enable_project_warnings(nebula-cli-support)
nebula_enable_project_warnings(nebula-freestanding-support)
nebula_enable_project_warnings(nebula-freestanding-transaction)
nebula_enable_project_warnings(nebula-boot-contract)
nebula_enable_project_warnings(nebula-protocol-abi-validator)
include(CTest)
if(BUILD_TESTING)
  include(cmake/NebulaTests.cmake)
endif()

# Keep this before every install rule so a corrupted protocol snapshot fails
# before the destination prefix is changed.
install(SCRIPT "${NEBULA_PROTOCOL_ABI_INSTALL_VERIFY_SCRIPT}")

install(TARGETS nebula
  RUNTIME DESTINATION bin
)

install(DIRECTORY
  ${CMAKE_CURRENT_SOURCE_DIR}/runtime
  DESTINATION include
  FILES_MATCHING PATTERN "*.hpp"
)

install(DIRECTORY
  ${NEBULA_GENERATED_STD_DIR}/
  DESTINATION share/nebula/std
  FILES_MATCHING PATTERN "*.nb"
)

install(DIRECTORY
  ${CMAKE_CURRENT_SOURCE_DIR}/tooling/registry
  DESTINATION share/nebula
  FILES_MATCHING
    PATTERN "__pycache__" EXCLUDE
    PATTERN "*.pyc" EXCLUDE
    PATTERN "*.py"
    PATTERN "README.md"
)

set(NEBULA_INSTALL_DOCS
  ${CMAKE_CURRENT_SOURCE_DIR}/LICENSE
  ${CMAKE_CURRENT_SOURCE_DIR}/VERSION
  ${CMAKE_CURRENT_SOURCE_DIR}/README.md
  ${CMAKE_CURRENT_SOURCE_DIR}/CHANGELOG.md
  ${CMAKE_CURRENT_SOURCE_DIR}/RELEASE_PROCESS.md
  ${CMAKE_CURRENT_SOURCE_DIR}/SECURITY.md
)
file(GLOB NEBULA_INSTALL_GUIDES CONFIGURE_DEPENDS
  "${CMAKE_CURRENT_SOURCE_DIR}/docs/*.md"
)
list(APPEND NEBULA_INSTALL_DOCS ${NEBULA_INSTALL_GUIDES})
set(NEBULA_RELEASE_NOTES "${CMAKE_CURRENT_SOURCE_DIR}/RELEASE_NOTES_v${NEBULA_VERSION}.md")
if(EXISTS "${NEBULA_RELEASE_NOTES}")
  list(APPEND NEBULA_INSTALL_DOCS "${NEBULA_RELEASE_NOTES}")
endif()

install(FILES ${NEBULA_INSTALL_DOCS}
  DESTINATION share/doc/nebula
)

# Keep established top-level docs flattened under share/doc/nebula while preserving
# nested claim-boundary docs by repository-relative directory.
install(DIRECTORY
  ${CMAKE_CURRENT_SOURCE_DIR}/docs/universeos
  DESTINATION share/doc/nebula/docs
  FILES_MATCHING PATTERN "*.md"
)

install(DIRECTORY
  ${CMAKE_CURRENT_SOURCE_DIR}/spec
  DESTINATION share/doc/nebula
  FILES_MATCHING
    PATTERN "*.md"
    PATTERN "*.ebnf"
)

install(DIRECTORY
  ${CMAKE_CURRENT_SOURCE_DIR}/rfcs
  DESTINATION share/doc/nebula
  FILES_MATCHING PATTERN "*.md"
)
