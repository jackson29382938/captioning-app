#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python="${CAPTIONING_PYTHON:-python3.12}"
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
  echo "Run this setup command on Apple Silicon macOS." >&2
  exit 1
fi
"$python" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
printf '\n%s\n' 'Start the smoke test with .venv/bin/python -m captioning.server serve'
