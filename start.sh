#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Prefer an explicitly activated environment, then the project installation.
if [[ -z "${VIRTUAL_ENV:-}" && -x .venv/bin/python ]]; then
  export PATH="$SCRIPT_DIR/.venv/bin:$PATH"
fi

# Python reads .env as data. Never source it, rewrite credentials or start a login.
if [[ "$#" -gt 0 ]]; then
  exec python src/slacksor.py "$@"
fi

read -r -p "Do you want to run in TUI mode (recommended) ? ('Y'/'y' - TUI, 'N'/'n' - Headless): " RUN_MODE

case "${RUN_MODE}" in
  Y|y)
    echo "Starting slacksor in TUI mode..."
    python src/slacksor.py
    ;;
  N|n)
    echo "Starting slacksor in headless mode..."
    python src/slacksor.py serve
    ;;
  *)
    echo "Invalid input. Starting slacksor in TUI mode by default..."
    python src/slacksor.py
    ;;
esac
