#!/usr/bin/env bash
# Paper Watch launcher (Linux / macOS / WSL). Run: ./start_linux_mac.sh
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  echo "First run: setting up Python environment..."
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || exit 1
fi
( sleep 4; (xdg-open http://localhost:5055 || open http://localhost:5055) >/dev/null 2>&1 ) &
exec .venv/bin/python app.py "$@"
