#!/usr/bin/env bash
# Bootstrap Homebrew on a disposable Linux release runner when needed.
set -euo pipefail
: "${GITHUB_PATH:?GitHub Actions path file required}"
: "${RUNNER_TEMP:?GitHub Actions temporary directory required}"
if ! command -v brew >/dev/null 2>&1; then
  revision=d17e74230425aaad45f4c5da9c7d563744cb9b80
  digest=1a3e980f037257256f665a6dd3a67091d6f760e62459ea73c1bbd2e454c6530b
  installer="$(mktemp "$RUNNER_TEMP/brew-installer.XXXXXX")"
  trap 'rm -f "$installer"' EXIT
  curl --proto '=https' --fail --silent --show-error --max-time 60 \
    "https://raw.githubusercontent.com/Homebrew/install/$revision/install.sh" -o "$installer"
  printf '%s  %s\n' "$digest" "$installer" | sha256sum --check --strict -
  NONINTERACTIVE=1 /bin/bash "$installer"
  echo "/home/linuxbrew/.linuxbrew/bin" >> "$GITHUB_PATH"
  echo "/home/linuxbrew/.linuxbrew/sbin" >> "$GITHUB_PATH"
fi
