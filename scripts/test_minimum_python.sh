#!/usr/bin/env bash
# Run from the repository root with the minimum registry Python on PATH.
set -euo pipefail

python3 -W error -c '
import sys
if sys.version_info[:2] != (3, 11):
    raise SystemExit(f"expected Python 3.11, got {sys.version}")
'

# Keep the registry checks independent of the analysis packages.
python3 -W error -m unittest discover -s tests/registry -p 'test*.py'

venv="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/nebula-gap.XXXXXX")"
trap 'rm -rf -- "$venv"' EXIT
python3 -m venv "$venv"
"$venv/bin/python" -m pip install --require-hashes -r tests/universe_os_gap_analysis/requirements.txt
"$venv/bin/python" -m pip check
"$venv/bin/python" -W error -m unittest \
  tests.universe_os_gap_analysis.test_legacy_public_surface \
  tests.universe_os_gap_analysis.test_final_validation.CommittedArtifactSetTests
