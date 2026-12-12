add_library(nebula-uos-input-hosted-core INTERFACE)
target_compile_features(nebula-uos-input-hosted-core INTERFACE cxx_std_20)
target_include_directories(nebula-uos-input-hosted-core INTERFACE
  ${CMAKE_CURRENT_SOURCE_DIR}/include
)

function(nebula_add_uos_input_hosted_component component_name)
  set(target_name "nebula-uos-input-hosted-${component_name}")
  add_library(${target_name} STATIC ${ARGN})
  target_link_libraries(${target_name} PUBLIC nebula-uos-input-hosted-core)
  nebula_enable_project_warnings(${target_name})
endfunction()

nebula_add_uos_input_hosted_component(desktop
  src/desktop.cpp
  src/standard_shortcuts.cpp
)
nebula_add_uos_input_hosted_component(mobile
  src/gesture_arena.cpp
  src/mobile.cpp
)
nebula_add_uos_input_hosted_component(debug
  src/debug_policy.cpp
)
nebula_add_uos_input_hosted_component(metrics
  src/metrics.cpp
)

# Compatibility aggregate for consumers that intentionally exercise all hosted
# model layers. The individual components remain independently linkable.
add_library(nebula-uos-input-hosted-model INTERFACE)
target_link_libraries(nebula-uos-input-hosted-model INTERFACE
  nebula-uos-input-hosted-desktop
  nebula-uos-input-hosted-mobile
  nebula-uos-input-hosted-debug
  nebula-uos-input-hosted-metrics
)

function(nebula_add_uos_input_hosted_test test_name source component_target)
  set(target_name "nebula-uos-input-hosted-${test_name}-tests")
  add_executable(${target_name} ${source})
  target_compile_features(${target_name} PRIVATE cxx_std_20)
  target_include_directories(${target_name} PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/tests
  )
  target_link_libraries(${target_name} PRIVATE
    ${component_target}
  )
  nebula_enable_project_warnings(${target_name})
  add_test(NAME ${target_name} COMMAND ${target_name})
  set_tests_properties(${target_name} PROPERTIES
    LABELS "experimental;universeos;hosted-input"
  )
endfunction()

nebula_add_uos_input_hosted_test(core tests/core_test.cpp nebula-uos-input-hosted-core)
nebula_add_uos_input_hosted_test(
  desktop tests/desktop_test.cpp nebula-uos-input-hosted-desktop
)
nebula_add_uos_input_hosted_test(mobile tests/mobile_test.cpp nebula-uos-input-hosted-mobile)
nebula_add_uos_input_hosted_test(debug tests/debug_test.cpp nebula-uos-input-hosted-debug)
nebula_add_uos_input_hosted_test(
  debug-state tests/debug_state_test.cpp nebula-uos-input-hosted-debug
)
nebula_add_uos_input_hosted_test(
  drain-reuse tests/drain_reuse_test.cpp nebula-uos-input-hosted-debug
)
nebula_add_uos_input_hosted_test(metrics tests/metrics_test.cpp nebula-uos-input-hosted-metrics)
nebula_add_uos_input_hosted_test(
  standard-shortcuts tests/standard_shortcuts_catalog_test.cpp nebula-uos-input-hosted-desktop
)

add_executable(nebula-uos-input-hosted-benchmark benchmark.cpp)
target_compile_features(nebula-uos-input-hosted-benchmark PRIVATE cxx_std_20)
target_link_libraries(nebula-uos-input-hosted-benchmark PRIVATE
  nebula-uos-input-hosted-debug
)
nebula_enable_project_warnings(nebula-uos-input-hosted-benchmark)
add_test(
  NAME nebula-uos-input-hosted-benchmark-smoke
  COMMAND nebula-uos-input-hosted-benchmark
)
set_tests_properties(nebula-uos-input-hosted-benchmark-smoke PROPERTIES
  LABELS "experimental;universeos;hosted-input;hosted-benchmark"
  PASS_REGULAR_EXPRESSION "evidence_scope=hosted_algorithm_only physical_latency_evidence=0"
)

add_custom_target(nebula-uos-input-hosted-test-binaries
  DEPENDS
    nebula-uos-input-hosted-core-tests
    nebula-uos-input-hosted-desktop-tests
    nebula-uos-input-hosted-mobile-tests
    nebula-uos-input-hosted-debug-tests
    nebula-uos-input-hosted-debug-state-tests
    nebula-uos-input-hosted-drain-reuse-tests
    nebula-uos-input-hosted-metrics-tests
    nebula-uos-input-hosted-standard-shortcuts-tests
    nebula-uos-input-hosted-benchmark
)
