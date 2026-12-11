#!/usr/bin/env bash
set -euo pipefail
umask 077
scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
runtime="$HOME/.local/share/liquid-agent/runtime"
python_dir="$runtime/python-3.12.16"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) platform=aarch64-apple-darwin; digest=141b69743c3d14686cce46e5264152f8f906ae31d41b2d8e2987542606ce24c9 ;;
  Darwin-x86_64) platform=x86_64-apple-darwin; digest=238b575ca849fbe0e74be01a52a52ea3585b807712063bea10a3190b77d90bc2 ;;
  Linux-x86_64) platform=x86_64-unknown-linux-gnu; digest=540c6895268822c90e4e285ce22badfce6846c3b36cf8aef62be97cd081a6b0b ;;
  Linux-aarch64) platform=aarch64-unknown-linux-gnu; digest=ea457787dd6b1e2eb9eb942b7a81a61a2e55c69b61cc0e7f66a36402235ba720 ;;
  *) echo "For this platform, follow the manual Python and Node.js installation guide."; exit 1 ;;
esac

echo 'LIQUID-Agent guided setup'
echo "Keep this extracted source folder: $(dirname "$scripts")"
echo "Setup downloads Python, Node.js, OpenAI Codex and dependencies for this account."
echo "Tools: $runtime"
echo "Commands: ${LIQUID_AGENT_GLOBAL_BIN:-$HOME/.local/bin} (added to your shell PATH by default)"
printf 'Continue with the download and installation? [y/N] '
read -r answer
case "$answer" in y|Y|yes|YES) ;; *) echo 'Setup cancelled.'; exit 0 ;; esac

if [ ! -x "$python_dir/bin/python3" ]; then
  echo 'Preparing Python 3.12...'
  mkdir -p "$runtime"
  stage="$(mktemp -d "$runtime/setup.XXXXXXXX")"
  trap 'rm -rf -- "$stage"' EXIT
  url="https://github.com/astral-sh/python-build-standalone/releases/download/20261208/cpython-3.12.16%2B20261208-$platform-install_only_stripped.tar.gz"
  curl --fail --location --proto '=https' --retry 2 --output "$stage/python.tar.gz" "$url"
  if command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$stage/python.tar.gz")"
  else
    actual="$(shasum -a 256 "$stage/python.tar.gz")"
  fi
  if [ "${actual%% *}" != "$digest" ]; then
    echo 'Python download verification failed. Check your connection and try again.' >&2
    exit 1
  fi
  tar -xzf "$stage/python.tar.gz" -C "$stage"
  if [ -e "$python_dir" ]; then
    echo "Python directory already exists. Check $python_dir before retrying." >&2
    exit 1
  fi
  mv "$stage/python" "$python_dir"
  rm -rf -- "$stage"
  trap - EXIT
fi
exec "$python_dir/bin/python3" -I "$scripts/install_guided.py" "$runtime"
