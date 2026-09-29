#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FRONTEND_DIR="$PROJECT_DIR/frontend"
ENV_NAME="${LIQUID_AGENT_ENV:-yang_mac}"
PORT="${PORT:-8765}"
URL_BASE="http://127.0.0.1:${PORT}"

find_conda() {
  if command -v conda >/dev/null 2>&1; then
    command -v conda
    return
  fi
  for candidate in "/opt/miniconda3/bin/conda" "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda"; do
    if [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return
    fi
  done
  return 1
}

open_browser() {
  local url="${URL_BASE}/?fresh=$(date +%s)#/agent"
  if command -v open >/dev/null 2>&1; then
    open "$url" >/dev/null 2>&1 || true
  else
    printf 'Open this URL in your browser: %s\n' "$url"
  fi
}

CONDA_BIN="$(find_conda || true)"
if [ -z "${CONDA_BIN:-}" ]; then
  echo "Could not find conda. Please install Miniconda/Anaconda, then try again."
  exit 1
fi

if command -v nc >/dev/null 2>&1 && nc -z 127.0.0.1 "$PORT" >/dev/null 2>&1; then
  echo "LiquidBiopsy web console is already running."
  echo "Opening $URL_BASE"
  open_browser
  exit 0
fi

echo "Starting LiquidBiopsy web console..."
echo "Project: $PROJECT_DIR"
echo "Environment: $ENV_NAME"
echo "URL: $URL_BASE"

if [ ! -d "$FRONTEND_DIR/node_modules" ]; then
  echo "First launch: installing the small web UI dependency set..."
  "$CONDA_BIN" run --no-capture-output -n "$ENV_NAME" npm --prefix "$FRONTEND_DIR" install
fi

exec "$CONDA_BIN" run --no-capture-output -n "$ENV_NAME" npm --prefix "$FRONTEND_DIR" run agent
