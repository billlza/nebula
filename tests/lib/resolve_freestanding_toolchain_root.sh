#!/bin/sh
set -eu

probe_capabilities=false
case "$#:$*" in
  0:) ;;
  1:--probe-capabilities) probe_capabilities=true ;;
  *)
    echo "usage: resolve_freestanding_toolchain_root.sh [--probe-capabilities]" >&2
    exit 2
    ;;
esac

if [ -n "${NEBULA_FREESTANDING_TOOLCHAIN_ROOT:-}" ]; then
  requested_root=$NEBULA_FREESTANDING_TOOLCHAIN_ROOT
elif [ "$(uname -s)" = "Darwin" ]; then
  if ! command -v brew >/dev/null 2>&1 || ! brew --prefix llvm >/dev/null 2>&1; then
    echo "freestanding contract tests require Homebrew LLVM or NEBULA_FREESTANDING_TOOLCHAIN_ROOT on macOS" >&2
    exit 1
  fi
  requested_root=$(brew --prefix llvm)
else
  compiler=$(command -v clang++ || true)
  if [ -z "$compiler" ]; then
    echo "freestanding contract tests require clang++ or NEBULA_FREESTANDING_TOOLCHAIN_ROOT" >&2
    exit 1
  fi
  requested_root=$(CDPATH='' cd -- "$(dirname -- "$compiler")/.." && pwd -P)
fi

case "$requested_root" in
  /*) ;;
  *)
    echo "freestanding toolchain root must be absolute: $requested_root" >&2
    exit 1
    ;;
esac

toolchain_root=$(CDPATH='' cd -- "$requested_root" && pwd -P)
compiler="$toolchain_root/bin/clang++"
if [ ! -f "$compiler" ] || [ ! -x "$compiler" ]; then
  echo "freestanding toolchain root does not contain executable bin/clang++: $toolchain_root" >&2
  exit 1
fi

script_root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
test_python=${NEBULA_TEST_PYTHON:-python3}
if ! command -v "$test_python" >/dev/null 2>&1; then
  echo "freestanding toolchain trust preflight requires Python 3.11+: $test_python" >&2
  exit 1
fi
if ! compiler=$(CDPATH='' cd -- "$script_root/.." && \
  "$test_python" -m lib.freestanding_toolchain_policy \
  --resolve-toolchain-root "$toolchain_root"); then
  exit 1
fi
compiler_directory=$(dirname -- "$compiler")

# VerifiedExecutableLease keeps snapshots beside the compiler so loader-relative
# dependencies and resource lookup remain unchanged. Probe that exact capability
# rather than treating a generic -w result as sufficient (notably under macOS SIP).
probe=$(mktemp "$compiler_directory/.nebula-toolchain-probe.XXXXXX") || {
  echo "freestanding compiler directory cannot host an owner-private execution lease: $compiler_directory" >&2
  exit 1
}
trap 'rm -f -- "$probe"' EXIT HUP INT TERM
if ! cp "$compiler" "$probe" || ! chmod 700 "$probe"; then
  echo "freestanding toolchain compiler could not be copied into an owner-private execution lease: $compiler" >&2
  exit 1
fi

if [ "$probe_capabilities" = true ]; then
  if ! (CDPATH='' cd -- "$script_root/.." && \
    "$test_python" -m lib.freestanding_toolchain_policy --probe-compiler "$probe"); then
    exit 1
  fi
fi

rm -f -- "$probe"
trap - EXIT HUP INT TERM

printf '%s\n' "$toolchain_root"
