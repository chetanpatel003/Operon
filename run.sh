#!/usr/bin/env bash
# macOS/Linux dev launcher — the equivalent of run.ps1. Creates .venv on first
# run, installs requirements, opens the browser, and runs the backend from
# source (no Tauri window; use build_mac.sh for the packaged .app).
set -euo pipefail
cd "$(dirname "$0")"

# Prefer a Homebrew Python 3.12: faster-whisper's compiled dependency
# (ctranslate2) doesn't yet ship wheels for the newest CPython releases.
PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
    for candidate in /opt/homebrew/opt/python@3.12/bin/python3.12 python3.12 python3.11 python3; do
        if command -v "$candidate" >/dev/null 2>&1; then PYTHON="$candidate"; break; fi
    done
fi

if [ ! -d .venv ]; then
    echo "Creating virtual environment with $PYTHON..."
    "$PYTHON" -m venv .venv
fi

.venv/bin/pip install -r requirements.txt --quiet

echo
echo "Starting Operon on http://127.0.0.1:7842 ..."
echo "Press Ctrl+C to stop."
echo

# Open the browser once the port is actually accepting connections, so the
# first paint isn't a connection-refused page.
(
    for _ in $(seq 1 100); do
        if nc -z 127.0.0.1 7842 2>/dev/null; then break; fi
        sleep 0.1
    done
    if command -v open >/dev/null 2>&1; then open "http://127.0.0.1:7842"; fi
) &

exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 7842
