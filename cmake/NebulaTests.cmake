# Python/release test registration and top-level contract-test orchestration.
find_package(Python3 COMPONENTS Interpreter REQUIRED)

add_test(
  NAME nebula-module-size-policy
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error
          ${CMAKE_CURRENT_SOURCE_DIR}/scripts/check_module_size.py
)
set_tests_properties(
  nebula-module-size-policy
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_subdirectory(experimental/universeos/input_hosted)
add_test(
  NAME nebula-case-manifest-schema-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness
          -p test_case_schema.py
          -v
)
set_tests_properties(
  nebula-case-manifest-schema-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_test(
  NAME nebula-case-status-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness
          -p test_status_*.py
          -v
)
set_tests_properties(
  nebula-case-status-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_test(
  NAME nebula-case-cli-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness
          -p test_cli.py
          -v
)
set_tests_properties(
  nebula-case-cli-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_test(
  NAME nebula-case-filesystem-sandbox-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness
          -p test_fs_sandbox.py
          -v
)
set_tests_properties(
  nebula-case-filesystem-sandbox-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_test(
  NAME nebula-hosted-registry-scenario-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/harness
          -p test_hosted_registry_scenario.py
          -v
)
set_tests_properties(
  nebula-hosted-registry-scenario-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_test(
  NAME nebula-registry-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/registry
          -p test_*.py
          -v
)
set_tests_properties(
  nebula-registry-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)
add_test(
  NAME nebula-release-quality-tests
  COMMAND ${CMAKE_COMMAND} -E env PYTHONDONTWRITEBYTECODE=1
          ${Python3_EXECUTABLE} -W error -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}/tests/release
          -p test_*.py
          -v
)
set_tests_properties(
  nebula-release-quality-tests
  PROPERTIES WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}
)

include("${CMAKE_CURRENT_LIST_DIR}/NebulaCppTests.cmake")

set(_nebula_contract_test_label "nebula-contract-suite")
foreach(_nebula_contract_shard RANGE 1 4)
  set(_nebula_contract_test_name
      "nebula-contract-tests-shard-${_nebula_contract_shard}-of-4")
  add_test(
    NAME ${_nebula_contract_test_name}
    COMMAND ${Python3_EXECUTABLE} -W error
            ${CMAKE_CURRENT_SOURCE_DIR}/tests/run.py
            --suite all
            --shard ${_nebula_contract_shard}/4
            --report text
            --binary $<TARGET_FILE:nebula>
  )
  # Each runner still enforces its per-step timeout. The 3000-second shard bound
  # matches the isolated CI shard job ceiling and protects against harness-level
  # hangs without imposing CTest's 1500-second default on the complete, growing
  # contract suite as one opaque process.
  set_tests_properties(
    ${_nebula_contract_test_name}
    PROPERTIES LABELS ${_nebula_contract_test_label}
               RESOURCE_LOCK nebula-contract-suite
               TIMEOUT 3000
  )
endforeach()

add_custom_target(nebula-contract-tests
  COMMAND ${CMAKE_CTEST_COMMAND}
          --output-on-failure
          --no-tests=error
          -L "^${_nebula_contract_test_label}$"
  VERBATIM
  DEPENDS nebula
  WORKING_DIRECTORY ${CMAKE_BINARY_DIR}
)
