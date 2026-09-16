"""Entry point for the frozen backend executable. The Tauri shell spawns
this as a sidecar process on startup and talks to it over
http://127.0.0.1:7842, exactly as a plain `uvicorn backend.main:app` would
during development (see backend/paths.py for how each mode resolves the
frontend/data directories).
"""

import uvicorn

from backend.main import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=7842, log_level="info")
