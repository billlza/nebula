#!/usr/bin/env bash
# Use the same inputs for the strict debug and sanitized compiler gates.
set -euo pipefail
binary="${1:?expected compiler path}"
directory="${2:?expected an empty diagnostic directory}"
mkdir -p "$directory"
failed=0
for fixture in result_try_run std_json_arrays_nested smoke; do
  output="$directory/$fixture"
  mkdir "$output"
  if ! "$binary" build "tests/fixtures/$fixture.nb" --emit-cpp --out-dir "$output" \
        2>&1 | tee "$directory/$fixture.log"; then
    echo "Compiler failed on $fixture" >&2
    failed=1
  elif [[ ! -s "$output/$fixture.cpp" ]]; then
    echo "Compiler did not emit $fixture.cpp" >&2
    failed=1
  fi
done
exit "$failed"
