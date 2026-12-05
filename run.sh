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


# requirements.lock is made for Python 3.12 (T5); other versions may not install it.
if [ "$(.venv/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])')" != "3.12" ]; then
    echo "Warning: .venv is not Python 3.12; requirements.lock is made for 3.12." >&2
fi
.venv/bin/pip install -r requirements.lock --quiet  # pinned, hash-checked (T5)

# T1: the API needs a launch token. From source, the backend writes it to the
# app's data folder (api-token, user-only) so the desktop app started with
# OCULIZ_EXTERNAL_BACKEND=1 can read it; the browser gets it in the URL
# fragment, which never reaches the server or its logs.
OCULIZ_API_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export OCULIZ_API_TOKEN
export OCULIZ_EXTERNAL_BACKEND=1

echo
echo "Starting Oculiz on http://127.0.0.1:7842/#token=$OCULIZ_API_TOKEN ..."
echo "Press Ctrl+C to stop."
echo

# Open the browser once the port is actually accepting connections, so the
# first paint isn't a connection-refused page.
(
    for _ in $(seq 1 100); do
        if nc -z 127.0.0.1 7842 2>/dev/null; then break; fi
        sleep 0.1
    done
    if command -v open >/dev/null 2>&1; then open "http://127.0.0.1:7842/#token=$OCULIZ_API_TOKEN"; fi
) &

exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 7842
