#!/usr/bin/env bash
set -euo pipefail
launcher="${LIQUID_AGENT_GLOBAL_BIN:-$HOME/.local/bin}/liquid-agent"
if [ ! -x "$launcher" ]; then
  echo 'First run install_liquid_agent.command in this folder.' >&2
  if [ -t 0 ]; then read -r -p 'Press Return to close. ' _ || true; fi
  exit 1
fi
exec "$launcher" web "$@"
