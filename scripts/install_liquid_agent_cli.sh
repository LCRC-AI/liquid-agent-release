#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Finder and terminal users must select a private storage location even for
# cloud-only installs. Automation passes --user-data-dir explicitly.
has_user_data_dir=0
for argument in "$@"; do
  case "$argument" in --user-data-dir|--user-data-dir=*) has_user_data_dir=1;; esac
done
if [ "$has_user_data_dir" -eq 0 ] && [ -t 0 ]; then
  printf 'Choose an absolute user data directory for credentials, memory, tasks, skills and models: ' >&2
  IFS= read -r selected_user_data_dir
  if [ -z "$selected_user_data_dir" ]; then echo 'A user data directory is required.' >&2; exit 2; fi
  set -- --user-data-dir "$selected_user_data_dir" "$@"
fi
# Python and Node remain prerequisites. Preserve the user's active environment.
if [ -n "${LIQUID_AGENT_ENV:-}" ]; then
  conda_binary="${CONDA_EXE:-$(command -v conda || true)}"
  if [ -z "$conda_binary" ]; then echo "Conda is required for LIQUID_AGENT_ENV." >&2; exit 1; fi
  exec "$conda_binary" run --no-capture-output -n "$LIQUID_AGENT_ENV" python "$PROJECT_DIR/scripts/install.py" "$@"
fi
if [ -n "${LIQUID_AGENT_PYTHON:-}" ]; then
  python_binary="$LIQUID_AGENT_PYTHON"
elif [ -n "${CONDA_PREFIX:-}" ] && [ -x "$CONDA_PREFIX/bin/python" ]; then
  python_binary="$CONDA_PREFIX/bin/python"
else
  python_binary="$(command -v python || command -v python3 || true)"
fi
if [ -z "$python_binary" ]; then
  echo "Python 3.11+ is required (3.12 recommended). Activate your environment or install Python first." >&2
  exit 1
fi
exec "$python_binary" "$PROJECT_DIR/scripts/install.py" "$@"
