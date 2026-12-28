#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
source ./toolchain.sh
work=$(mktemp -d "$2/.activity-check.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
"${swift[@]}" "${sources[@]}" Sources/NebulaConsole.swift -o "$work/console" < /dev/null
"${swift[@]}" "${sources[@]}" Tests/ActivityChecks.swift Tests/OperationsChecks.swift -o "$work/activity-checks" < /dev/null
"$work/activity-checks" "$1" "$sample" "$3" "$4" "$5"
