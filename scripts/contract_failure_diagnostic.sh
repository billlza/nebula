#!/usr/bin/env bash
# Exercise the historically failing cases through the bounded test runner.
# Service launch, shutdown and output collection belong to the case itself.
# Usage: scripts/contract_failure_diagnostic.sh [binary] [case-filter...]
set -euo pipefail

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo_root"
binary="${1:-build/nebula}"
if (( $# > 0 )); then
  shift
fi
filters=("$@")
if (( ${#filters[@]} == 0 )); then
  filters=(
    TST-060-install-ps1-help-surface
    TST-201-competitive-benchmark-matrix-crypto-smoke
    TST-176-reverse-proxy-backend-service-smoke
  )
fi

mkdir -p diag
reports="$(mktemp -d diag/contracts.XXXXXXXX)"
echo "Contract reports: $reports"
failed=0
for index in "${!filters[@]}"; do
  filter="${filters[$index]}"
  echo "::group::harness $filter"
  if ! python3 -W error tests/run.py --suite all --filter "$filter" \
      --fail-on-skip --timeout 600 --report text --binary "$binary" \
      --text-out "$reports/$index.txt" --json-out "$reports/$index.json" \
      --junit-out "$reports/$index.xml"; then
    echo "Contract filter failed: $filter" >&2
    failed=1
  fi
  echo "::endgroup::"
done
exit "$failed"
