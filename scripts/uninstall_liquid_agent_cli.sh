#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_binary="${LIQUID_AGENT_PYTHON:-$(command -v python || command -v python3 || true)}"
if [ -z "$python_binary" ]; then
  echo "Activate the Python environment used for installation, or set LIQUID_AGENT_PYTHON." >&2
  exit 1
fi
exec "$python_binary" "$PROJECT_DIR/scripts/uninstall.py" "$@"
