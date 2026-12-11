#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command_dir="${LIQUID_AGENT_GLOBAL_BIN:-$HOME/.local/bin}"
receipt="$command_dir/.liquid-agent-install.json"
if [ -f "$receipt" ]; then
  reader="$HOME/.local/share/liquid-agent/runtime/environment/bin/python"
  if [ ! -x "$reader" ]; then
    reader="$(command -v python3 || command -v python || true)"
  fi
  if [ -z "$reader" ]; then
    echo 'Python is required to read the installed interpreter from the receipt.' >&2
    exit 1
  fi
  python_binary="$("$reader" - "$receipt" <<'PY'
import json, sys
with open(sys.argv[1], encoding='utf-8') as stream:
    print(json.load(stream).get('python', ''))
PY
)"
  if [ ! -x "$python_binary" ]; then
    echo 'The Python environment recorded by this installation is unavailable.' >&2
    exit 1
  fi
  export LIQUID_AGENT_COMMAND_DIR="$command_dir"
  export LIQUID_AGENT_UPDATE_BOOTSTRAP=1
  exec "$python_binary" "$PROJECT_DIR/scripts/update.py" "$@"
fi
if [ -n "${LIQUID_AGENT_PYTHON:-}" ]; then
  python_binary="$LIQUID_AGENT_PYTHON"
elif [ -n "${CONDA_PREFIX:-}" ] && [ -x "$CONDA_PREFIX/bin/python" ]; then
  python_binary="$CONDA_PREFIX/bin/python"
else
  python_binary="$(command -v python || command -v python3 || true)"
fi
if [ -z "$python_binary" ]; then
  echo 'Python 3.11+ is required to update Liquid Agent.' >&2
  exit 1
fi
exec "$python_binary" "$PROJECT_DIR/scripts/update.py" "$@"
