#!/bin/sh
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  printf '%s\n' "Python 3.9+ is required. Install Python, then run python3 app.py." 
  exit 1
fi
exec python3 app.py
