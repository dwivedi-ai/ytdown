#!/usr/bin/env bash
# Start ytdown on Linux/macOS. First run creates .venv; every run updates yt-dlp.
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up..."
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install -q --disable-pip-version-check -U -r requirements.txt \
  || echo "warning: couldn't update yt-dlp (offline?), using the installed version"
exec .venv/bin/python -m ytdown "$@"
