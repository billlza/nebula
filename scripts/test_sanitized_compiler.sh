#!/usr/bin/env bash
# The same targets and failing inputs must be checked locally and in CI.
set -euo pipefail

build="${1:-build-sanitize}"
cases=(
  nebula-freestanding-toolchain-signal-tests
  nebula-freestanding-transaction-tests
  nebula-host-process-tests
  nebula-compiler-process-containment-tests
  nebula-termination-signal-tests
  nebula-verified-executable-lease-tests
  nebula-nir-analysis-tests
  nebula-project-inputs-tests
  nebula-artifact-metadata-tests
)
cmake --build "$build" --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}" --target \
  nebula "${cases[@]}" nebula-uos-input-hosted-test-binaries

smoke_root="$(mktemp -d "${RUNNER_TEMP:-/tmp}/nebula-sanitizer-smoke.XXXXXX")"
trap 'rm -rf "$smoke_root"' EXIT
cp tests/fixtures/smoke.nb "$smoke_root/smoke.nb"
"$build/nebula" test --dir "$smoke_root"
for fixture in result_try_run std_json_arrays_nested smoke; do
  "$build/nebula" build "tests/fixtures/$fixture.nb" --emit-cpp --out-dir "$smoke_root/$fixture"
done
for name in "${cases[@]}"; do
  ctest --test-dir "$build" --no-tests=error --output-on-failure -R "^$name$"
done
ctest --test-dir "$build" --no-tests=error --output-on-failure -L hosted-input
