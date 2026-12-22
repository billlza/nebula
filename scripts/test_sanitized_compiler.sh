#!/usr/bin/env bash
# The same targets and failing inputs must be checked locally and in CI.
set -euo pipefail

build="${1:-build-sanitize}"
cases=(
  nebula-freestanding-toolchain-signal-tests
  nebula-freestanding-transaction-tests
  nebula-host-process-tests
  nebula-hosted-tool-batch-tests
  nebula-staged-file-tests
  nebula-source-span-tests
  nebula-lsp-symbol-tests
  nebula-format-alignment-tests
  nebula-format-syntax-tests
  nebula-hosted-artifact-transaction-tests
  nebula-local-registry-file-copy-tests
  nebula-compiler-process-containment-tests
  nebula-termination-signal-tests
  nebula-verified-executable-lease-tests
  nebula-match-expression-tests
  nebula-nir-analysis-tests
  nebula-cpp-backend-tests
  nebula-runtime-bytes-tests
  nebula-crypto-storage-tests
  nebula-runtime-json-tests
  nebula-runtime-http-tests
  nebula-runtime-reactor-tests
  nebula-runtime-region-tests
  nebula-runtime-process-tests
  nebula-benchmark-report-tests
  nebula-project-inputs-tests
  nebula-artifact-metadata-tests
  nebula-pipeline-disk-cache-tests
  nebula-sha256-tests
)
cmake --build "$build" --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}" --target \
  nebula "${cases[@]}" nebula-uos-input-hosted-test-binaries

smoke_root="$(mktemp -d "${RUNNER_TEMP:-/tmp}/nebula-sanitizer-smoke.XXXXXX")"
trap 'rm -rf "$smoke_root"' EXIT
cp tests/fixtures/smoke.nb "$smoke_root/smoke.nb"
"$build/nebula" test --dir "$smoke_root"
bash scripts/test_compiler_crash_inputs.sh "$build/nebula" "$smoke_root/regressions"
for name in "${cases[@]}"; do
  ctest --test-dir "$build" --no-tests=error --output-on-failure -R "^$name$"
done
ctest --test-dir "$build" --no-tests=error --output-on-failure -L hosted-input
