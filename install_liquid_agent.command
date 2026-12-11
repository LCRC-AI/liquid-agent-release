#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$#" -gt 0 ] || [ ! -t 0 ] || [ -n "${LIQUID_AGENT_PYTHON:-}${LIQUID_AGENT_ENV:-}" ]; then
  exec bash "$PROJECT_DIR/scripts/install_liquid_agent_cli.sh" "$@"
fi
if bash "$PROJECT_DIR/scripts/install_guided.sh"; then
  exit 0
else
  status=$?
  read -r -p 'Setup stopped. Read the message above, then press Return to close. ' _ || true
  exit "$status"
fi
