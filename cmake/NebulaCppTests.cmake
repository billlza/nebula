# Native test executables and their CTest registrations.
add_executable(nebula-freestanding-support-tests
  tests/cpp/freestanding_support_test.cpp
)
target_include_directories(nebula-freestanding-support-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-freestanding-support-tests)
target_link_libraries(nebula-freestanding-support-tests PRIVATE
  nebula-cli-support
  nebula-freestanding-support
)
add_test(
  NAME nebula-freestanding-support-tests
  COMMAND nebula-freestanding-support-tests
)

add_executable(nebula-protocol-abi-contract-tests
  tests/cpp/protocol_abi_contract_test.cpp
)
target_include_directories(nebula-protocol-abi-contract-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-protocol-abi-contract-tests)
target_link_libraries(nebula-protocol-abi-contract-tests PRIVATE
  nebula-boot-contract
  nebula-cli-support
)
add_test(
  NAME nebula-protocol-abi-contract-tests
  COMMAND nebula-protocol-abi-contract-tests
)
add_test(
  NAME nebula-protocol-install-snapshot-tests
  COMMAND ${CMAKE_COMMAND}
          "-DNEBULA_SOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
          "-DNEBULA_TEST_BINARY_DIR=${CMAKE_CURRENT_BINARY_DIR}/tests/protocol-install-snapshot"
          "-DNEBULA_CMAKE_COMMAND=${CMAKE_COMMAND}"
          "-DNEBULA_GENERATOR=${CMAKE_GENERATOR}"
          -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cmake/protocol_install_snapshot_test.cmake"
)

add_executable(nebula-sha256-tests tests/cpp/sha256_test.cpp)
target_include_directories(nebula-sha256-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
nebula_enable_project_warnings(nebula-sha256-tests)
target_link_libraries(nebula-sha256-tests PRIVATE nebula-cli-support)
add_test(NAME nebula-sha256-tests COMMAND nebula-sha256-tests)

add_executable(nebula-pipeline-disk-cache-tests tests/cpp/pipeline_disk_cache_test.cpp)
target_include_directories(nebula-pipeline-disk-cache-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
target_link_libraries(nebula-pipeline-disk-cache-tests PRIVATE nebula-cli-support)
nebula_enable_project_warnings(nebula-pipeline-disk-cache-tests)
add_test(NAME nebula-pipeline-disk-cache-tests COMMAND nebula-pipeline-disk-cache-tests)

add_executable(nebula-artifact-metadata-tests
  tests/cpp/artifact_metadata_test.cpp
)
target_include_directories(nebula-artifact-metadata-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-artifact-metadata-tests)
target_link_libraries(nebula-artifact-metadata-tests PRIVATE nebula-cli-support)
add_test(
  NAME nebula-artifact-metadata-tests
  COMMAND nebula-artifact-metadata-tests
)

add_executable(nebula-package-identity-tests
  tests/cpp/package_identity_test.cpp
  cli/package_identity.cpp
)
target_include_directories(nebula-package-identity-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-package-identity-tests)
add_test(
  NAME nebula-package-identity-tests
  COMMAND nebula-package-identity-tests
)

add_executable(nebula-local-registry-transaction-tests
  tests/cpp/local_registry_transaction_test.cpp
  $<TARGET_OBJECTS:nebula-digests>
  cli/staged_file.cpp
  cli/local_registry_filesystem.cpp
  cli/local_registry_lock.cpp
  cli/local_registry_source_copy.cpp
  cli/local_registry_transaction.cpp
  cli/local_registry_tree.cpp
  cli/package_identity.cpp
)
target_include_directories(nebula-local-registry-transaction-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-local-registry-transaction-tests)
target_compile_definitions(nebula-local-registry-transaction-tests PRIVATE
  NEBULA_LOCAL_REGISTRY_TRANSACTION_TESTING=1
)
if(WIN32)
  target_sources(nebula-local-registry-transaction-tests PRIVATE
    cli/windows_private_security.cpp
  )
  target_link_libraries(nebula-local-registry-transaction-tests PRIVATE advapi32)
endif()
add_test(
  NAME nebula-local-registry-transaction-tests
  COMMAND nebula-local-registry-transaction-tests
)

add_executable(nebula-local-registry-file-copy-tests
  tests/cpp/local_registry_file_copy_test.cpp
  $<TARGET_OBJECTS:nebula-digests>
  cli/staged_file.cpp
  cli/local_registry_filesystem.cpp
  cli/local_registry_source_copy.cpp
)
target_include_directories(nebula-local-registry-file-copy-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-local-registry-file-copy-tests)
if(WIN32)
  target_sources(nebula-local-registry-file-copy-tests PRIVATE
    cli/windows_private_security.cpp
  )
  target_link_libraries(nebula-local-registry-file-copy-tests PRIVATE advapi32)
endif()
add_test(
  NAME nebula-local-registry-file-copy-tests
  COMMAND nebula-local-registry-file-copy-tests
)

add_executable(nebula-hosted-artifact-transaction-tests
  tests/cpp/hosted_artifact_transaction_test.cpp
  $<TARGET_OBJECTS:nebula-digests>
  cli/artifact_metadata.cpp
  cli/atomic_file.cpp
  cli/hosted_artifact_transaction.cpp
  cli/staged_file.cpp
  cli/path_security.cpp
)
target_include_directories(nebula-hosted-artifact-transaction-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-hosted-artifact-transaction-tests)
target_compile_definitions(nebula-hosted-artifact-transaction-tests PRIVATE
  NEBULA_HOSTED_ARTIFACT_TRANSACTION_TESTING=1
)
if(WIN32)
  target_sources(nebula-hosted-artifact-transaction-tests PRIVATE
    cli/windows_object_identity.cpp
    cli/windows_private_security.cpp
  )
  target_link_libraries(nebula-hosted-artifact-transaction-tests PRIVATE advapi32)
endif()
add_test(
  NAME nebula-hosted-artifact-transaction-tests
  COMMAND nebula-hosted-artifact-transaction-tests
)

foreach(component IN ITEMS result bytes json http file_io lifetimes pinned)
  set(runtime_test "nebula-runtime-${component}-tests")
  add_executable(${runtime_test} tests/cpp/runtime_${component}_test.cpp)
  target_include_directories(${runtime_test} PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
  nebula_enable_project_warnings(${runtime_test})
  add_test(NAME ${runtime_test} COMMAND ${runtime_test})
endforeach()
unset(runtime_test)
# Exercise the hosted C++23 string writer. The HTTP suite uses the same join
# routine in the compiler's C++20 mode.
if("cxx_std_23" IN_LIST CMAKE_CXX_COMPILE_FEATURES)
  target_compile_features(nebula-runtime-bytes-tests PRIVATE cxx_std_23)
endif()
set_tests_properties(nebula-runtime-http-tests PROPERTIES TIMEOUT 45)
if(WIN32)
  target_link_libraries(nebula-runtime-http-tests PRIVATE ws2_32)
  target_link_libraries(nebula-runtime-lifetimes-tests PRIVATE ws2_32)
endif()

add_executable(nebula-ui-patch-reference-tests tests/cpp/ui_patch_reference_test.cpp)
target_include_directories(nebula-ui-patch-reference-tests PRIVATE
  "${CMAKE_CURRENT_SOURCE_DIR}/benchmarks/app_platform/reference/cpp/common"
)
nebula_enable_project_warnings(nebula-ui-patch-reference-tests)
add_test(NAME nebula-ui-patch-reference-tests COMMAND nebula-ui-patch-reference-tests)

add_executable(nebula-crypto-storage-tests tests/cpp/crypto_storage_test.cpp)
target_include_directories(nebula-crypto-storage-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
  ${CMAKE_CURRENT_SOURCE_DIR}/official/nebula-crypto/native/include
)
nebula_enable_project_warnings(nebula-crypto-storage-tests)
add_test(NAME nebula-crypto-storage-tests COMMAND nebula-crypto-storage-tests)

add_executable(nebula-host-process-tests
  tests/cpp/host_process_test.cpp
  cli/compiler_process.cpp
  cli/host_process.cpp
  cli/termination_signal.cpp
)
target_include_directories(nebula-host-process-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-host-process-tests)
target_compile_definitions(nebula-host-process-tests PRIVATE
  NEBULA_HOST_PROCESS_TESTING=1
)
add_test(
  NAME nebula-host-process-tests
  COMMAND nebula-host-process-tests
)

add_executable(nebula-hosted-toolchain-tests
  tests/cpp/hosted_toolchain_test.cpp
)
target_include_directories(nebula-hosted-toolchain-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-hosted-toolchain-tests)
target_link_libraries(nebula-hosted-toolchain-tests PRIVATE nebula-cli-support)
add_test(
  NAME nebula-hosted-toolchain-tests
  COMMAND nebula-hosted-toolchain-tests
)

add_executable(nebula-hosted-tool-batch-tests
  tests/cpp/hosted_tool_batch_test.cpp
)
target_include_directories(nebula-hosted-tool-batch-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-hosted-tool-batch-tests)
target_link_libraries(nebula-hosted-tool-batch-tests PRIVATE nebula-cli-support)
add_test(
  NAME nebula-hosted-tool-batch-tests
  COMMAND nebula-hosted-tool-batch-tests
)

add_executable(nebula-hosted-native-dependencies-tests
  tests/cpp/hosted_native_dependencies_test.cpp
)
target_include_directories(nebula-hosted-native-dependencies-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-hosted-native-dependencies-tests)
target_link_libraries(nebula-hosted-native-dependencies-tests PRIVATE nebula-cli-support)
add_test(
  NAME nebula-hosted-native-dependencies-tests
  COMMAND nebula-hosted-native-dependencies-tests
)

add_executable(nebula-hosted-object-workspace-tests
  tests/cpp/hosted_object_workspace_test.cpp
)
target_include_directories(nebula-hosted-object-workspace-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
nebula_enable_project_warnings(nebula-hosted-object-workspace-tests)
target_link_libraries(nebula-hosted-object-workspace-tests PRIVATE nebula-cli-support)
add_test(
  NAME nebula-hosted-object-workspace-tests
  COMMAND nebula-hosted-object-workspace-tests
)

add_executable(nebula-source-span-tests tests/cpp/source_span_test.cpp)
target_link_libraries(nebula-source-span-tests PRIVATE nebula-syntax)
nebula_enable_project_warnings(nebula-source-span-tests)
add_test(NAME nebula-source-span-tests COMMAND nebula-source-span-tests)

add_executable(nebula-number-io-tests tests/cpp/number_io_test.cpp)
target_link_libraries(nebula-number-io-tests PRIVATE nebula-syntax nebula-cli-support)
nebula_enable_project_warnings(nebula-number-io-tests)
add_test(NAME nebula-number-io-tests COMMAND nebula-number-io-tests)

add_executable(nebula-lsp-symbol-tests tests/cpp/lsp_symbols_test.cpp)
target_include_directories(nebula-lsp-symbol-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
nebula_enable_project_warnings(nebula-lsp-symbol-tests)
add_test(NAME nebula-lsp-symbol-tests COMMAND nebula-lsp-symbol-tests)

add_executable(nebula-format-alignment-tests tests/cpp/format_alignment_test.cpp)
target_include_directories(nebula-format-alignment-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
nebula_enable_project_warnings(nebula-format-alignment-tests)
add_test(NAME nebula-format-alignment-tests COMMAND nebula-format-alignment-tests)

add_executable(nebula-format-syntax-tests tests/cpp/format_syntax_test.cpp)
target_link_libraries(nebula-format-syntax-tests PRIVATE nebula-syntax)
nebula_enable_project_warnings(nebula-format-syntax-tests)
add_test(NAME nebula-format-syntax-tests COMMAND nebula-format-syntax-tests)

add_executable(nebula-staged-file-tests tests/cpp/staged_file_test.cpp)
target_include_directories(nebula-staged-file-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
nebula_enable_project_warnings(nebula-staged-file-tests)
target_link_libraries(nebula-staged-file-tests PRIVATE nebula-cli-support)
add_test(NAME nebula-staged-file-tests COMMAND nebula-staged-file-tests)

add_executable(nebula-verified-executable-lease-tests
  tests/cpp/verified_executable_lease_test.cpp
  cli/verified_executable_lease.cpp
)
target_include_directories(nebula-verified-executable-lease-tests PRIVATE
  ${NEBULA_GENERATED_INCLUDE_DIR}
)
target_compile_definitions(nebula-verified-executable-lease-tests PRIVATE
  NEBULA_VERIFIED_EXECUTABLE_LEASE_TESTING=1
)
nebula_enable_project_warnings(nebula-verified-executable-lease-tests)
target_link_libraries(nebula-verified-executable-lease-tests PRIVATE nebula-cli-support)
add_test(
  NAME nebula-verified-executable-lease-tests
  COMMAND nebula-verified-executable-lease-tests
)

if(WIN32)
  add_executable(nebula-windows-file-deletion-tests tests/cpp/windows_file_deletion_test.cpp)
  target_include_directories(nebula-windows-file-deletion-tests PRIVATE
    ${NEBULA_GENERATED_INCLUDE_DIR}
  )
  target_link_libraries(nebula-windows-file-deletion-tests PRIVATE nebula-cli-support Threads::Threads)
  nebula_enable_project_warnings(nebula-windows-file-deletion-tests)
  add_test(NAME nebula-windows-file-deletion-tests COMMAND nebula-windows-file-deletion-tests)
  set_tests_properties(nebula-windows-file-deletion-tests PROPERTIES TIMEOUT 20)
endif()

if(APPLE)
  add_executable(nebula-darwin-process-group-tests tests/cpp/darwin_process_group_test.cpp)
  target_include_directories(nebula-darwin-process-group-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
  target_link_libraries(nebula-darwin-process-group-tests PRIVATE Threads::Threads)
  nebula_enable_project_warnings(nebula-darwin-process-group-tests)
  add_test(NAME nebula-darwin-process-group-tests COMMAND nebula-darwin-process-group-tests)
  set_tests_properties(nebula-darwin-process-group-tests PROPERTIES TIMEOUT 20)
endif()

if(UNIX)
  add_executable(nebula-compiler-process-containment-tests
    tests/cpp/compiler_process_containment_test.cpp
    cli/compiler_process.cpp
  )
  target_include_directories(nebula-compiler-process-containment-tests PRIVATE
    ${NEBULA_GENERATED_INCLUDE_DIR}
  )
  nebula_enable_project_warnings(nebula-compiler-process-containment-tests)
  add_test(
    NAME nebula-compiler-process-containment-tests
    COMMAND nebula-compiler-process-containment-tests
  )

  add_executable(nebula-freestanding-transaction-tests
    tests/cpp/freestanding_transaction_test.cpp
  )
  target_include_directories(nebula-freestanding-transaction-tests PRIVATE
    ${NEBULA_GENERATED_INCLUDE_DIR}
  )
  target_link_libraries(nebula-freestanding-transaction-tests PRIVATE
    nebula-freestanding-transaction
  )
  nebula_enable_project_warnings(nebula-freestanding-transaction-tests)
  add_test(
    NAME nebula-freestanding-transaction-tests
    COMMAND nebula-freestanding-transaction-tests
  )

  add_executable(nebula-freestanding-toolchain-signal-tests
    tests/cpp/freestanding_toolchain_signal_test.cpp
    $<TARGET_OBJECTS:nebula-digests>
    cli/artifact_metadata.cpp
    cli/atomic_file.cpp
    cli/compiler_process.cpp
    cli/elf_object.cpp
    cli/freestanding_object.cpp
    cli/freestanding_toolchain.cpp
    cli/host_process.cpp
    cli/log_value.cpp
    cli/path_security.cpp
    cli/termination_signal.cpp
    cli/verified_executable_lease.cpp
  )
  target_include_directories(nebula-freestanding-toolchain-signal-tests PRIVATE
    ${NEBULA_GENERATED_INCLUDE_DIR}
  )
  target_compile_definitions(nebula-freestanding-toolchain-signal-tests PRIVATE
    NEBULA_FREESTANDING_TOOLCHAIN_TESTING=1
    NEBULA_FREESTANDING_TRANSACTION_TESTING=1
    NEBULA_VERIFIED_EXECUTABLE_LEASE_TESTING=1
  )
  nebula_enable_project_warnings(nebula-freestanding-toolchain-signal-tests)
  add_test(
    NAME nebula-freestanding-toolchain-signal-tests
    COMMAND nebula-freestanding-toolchain-signal-tests
  )

  add_executable(nebula-termination-signal-tests
    tests/cpp/termination_signal_test.cpp
    cli/termination_signal.cpp
  )
  target_include_directories(nebula-termination-signal-tests PRIVATE
    ${NEBULA_GENERATED_INCLUDE_DIR}
  )
  nebula_enable_project_warnings(nebula-termination-signal-tests)
  add_test(
    NAME nebula-termination-signal-tests
    COMMAND nebula-termination-signal-tests
  )
endif()

add_executable(nebula-match-expression-tests tests/cpp/match_expression_test.cpp)
target_include_directories(nebula-match-expression-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
# Keep the compiler at C++20 and exercise its recursive headers in the hosted
# language mode whenever this compiler also implements C++23.
if("cxx_std_23" IN_LIST CMAKE_CXX_COMPILE_FEATURES)
  target_compile_features(nebula-match-expression-tests PRIVATE cxx_std_23)
endif()
nebula_enable_project_warnings(nebula-match-expression-tests)
add_test(NAME nebula-match-expression-tests COMMAND nebula-match-expression-tests)

add_executable(nebula-cpp-backend-tests tests/cpp/cpp_backend_test.cpp)
target_link_libraries(nebula-cpp-backend-tests PRIVATE nebula-cpp-backend Threads::Threads)
nebula_enable_project_warnings(nebula-cpp-backend-tests)
add_test(NAME nebula-cpp-backend-tests COMMAND nebula-cpp-backend-tests)

add_executable(nebula-nir-analysis-tests tests/cpp/nir_analysis_test.cpp)
target_link_libraries(nebula-nir-analysis-tests PRIVATE nebula-nir-analysis)
nebula_enable_project_warnings(nebula-nir-analysis-tests)
add_test(NAME nebula-nir-analysis-tests COMMAND nebula-nir-analysis-tests)

add_executable(nebula-project-inputs-tests
  tests/cpp/project_inputs_test.cpp
  cli/project_fingerprints.cpp
  cli/project_package_sources.cpp
  cli/project_path_identity.cpp
  $<TARGET_OBJECTS:nebula-digests>
)
target_include_directories(nebula-project-inputs-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
nebula_enable_project_warnings(nebula-project-inputs-tests)
add_test(NAME nebula-project-inputs-tests COMMAND nebula-project-inputs-tests)

add_executable(nebula-benchmark-report-tests tests/cpp/benchmark_report_test.cpp)
target_include_directories(nebula-benchmark-report-tests PRIVATE ${NEBULA_GENERATED_INCLUDE_DIR})
target_link_libraries(nebula-benchmark-report-tests PRIVATE nebula-cli-support)
nebula_enable_project_warnings(nebula-benchmark-report-tests)
add_test(NAME nebula-benchmark-report-tests COMMAND nebula-benchmark-report-tests)
