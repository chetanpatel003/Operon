"""Entry point for the frozen backend executable. The Tauri shell spawns
this as a sidecar process on startup and talks to it over
http://127.0.0.1:7842, exactly as a plain `uvicorn backend.main:app` would
during development (see backend/paths.py for how each mode resolves the
frontend/data directories).
"""

import multiprocessing

if __name__ == "__main__":
    # Must run first. Libraries start helper processes (loading the speech
    # model starts multiprocessing's resource tracker); in a frozen app each
    # helper re-runs this executable, and without freeze_support() that
    # started a whole second backend instead. Each copy read every saved key
    # (one macOS keychain dialog per key, again and again) and then died on
    # "address already in use".
    multiprocessing.freeze_support()

    import os
    import sys

    if sys.argv[1:2] == ["--run-script"] and len(sys.argv) == 3:
        # Files: one approved script, alone in this process, fenced by an audit hook (no server starts).
        from backend.companion.script_child import run as run_script

        sys.exit(run_script(sys.argv[2]))

    if sys.argv[1:3] == ["--self-check", "files"]:
        # Phase 8 smoke check: the bundle has pypdf, Pillow and psutil and they work (a temp folder only;
        # no server starts, nothing is opened). Prints one JSON line; exit 0 when all three worked.
        from backend.companion.platform.selfcheck import files_check

        sys.exit(files_check())

    if sys.argv[1:2] == ["--mcp"]:
        # E5: the engine for other agents on this computer, as a local MCP server over stdio. No port is opened;
        # off until the user turns it on in Settings → Engine.
        from backend.companion.engine.mcp import main as mcp_main

        sys.exit(mcp_main())

    if sys.argv[1:2] == ["--doctor"]:
        # The engine's doctor: permissions, drivers, Oculiz AI, the engine's state, in plain English. Read only: no
        # server starts, nothing is opened or clicked, no model is called.
        from backend.companion.engine.doctor import main as doctor_main

        sys.exit(doctor_main())

    if sys.argv[1:2] == ["--eval"]:
        # Item 6: the live checks: each case's words go through session.handle as the type box sends them, and code
        # judges what was said, the cards, the files made and the window in front. Every card is answered No.
        from backend.companion.engine.evals import main as eval_main

        sys.exit(eval_main(sys.argv[2:]))

    import uvicorn

    from backend.main import app

    # OCULIZ_PORT: a test server on another port (security.py allows that host too).
    port = int(os.environ.get("OCULIZ_PORT", "").strip() or 7842)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
