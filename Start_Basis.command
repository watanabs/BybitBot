#!/bin/zsh
cd "$(dirname "$0")"
if [[ -x .venv/bin/python ]]; then
  exec .venv/bin/python dashboard.py
else
  exec python3 dashboard.py
fi
