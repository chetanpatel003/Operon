# Oculiz

Oculiz is a desktop AI assistant for macOS and Windows. It routes each request
to a suitable AI model, and its on-screen **companion** sits next to the
cursor: hold a key, type, or say "Hey Oculiz", and it answers, points at
controls on screen and guides you step by step. Longer work runs as background
jobs. Detail lives in `docs/`, `ARCHITECTURE.md` and `BUILDING-ON-MACOS.md`.

## Layout

- `backend/` — Python agent (FastAPI on `127.0.0.1:7842`, `backend/main.py`).
  - `backend/companion/` — the companion: one turn (`session.py`), script
    protocol (`script.py`), accessibility (`uia.py` on Windows, `ax.py` on macOS),
    windows/monitors (`displays.py`, `macos.py`), capture, voice, routes.
  - `backend/agents/` — background jobs (`jobs.py`) and their tools.
  - `backend/clients/` — model clients, including Oculiz AI (the worker).
- `frontend/` — the app UI and the companion overlay (`companion.js`).
- `src-tauri/` — Rust shell (Tauri). `src/main.rs` picks `companion.rs`
  (Windows hooks, `SendInput`) or `companion_mac.rs` (Quartz event tap) at
  compile time; synthetic input is tagged `OCULIZ_INJECTED`.
- `worker/` — Cloudflare Worker + D1: sign-in, Oculiz AI proxy
  (OpenRouter, Workers AI, Gemini first for screenshots), connected apps.
  `cloud/` is a Python mirror of the same API.
- `tests/` — pytest suite.

## Run and test

- Tests: `.venv/bin/python -m pytest tests/` (asyncio auto mode, `pytest.ini`).
  Companion tests: `tests/test_companion_script.py`, `tests/test_companion_privacy.py`.
- Backend from source (macOS/Linux): `./run.sh` → http://127.0.0.1:7842
  (creates `.venv`, installs `requirements.txt`). Windows: `run.ps1`.
- Desktop app: `./build_mac.sh` (macOS `.app`/`.dmg` via `cargo tauri build`),
  `build_exe.ps1` (Windows installer).
- Rust check only: `cd src-tauri && cargo check`.
- Worker: `cd worker && npm run dev` (wrangler dev) / `npm run deploy`.

## Companion

The companion is being rebuilt in phases.

- [docs/companion-architecture.md](docs/companion-architecture.md) — the
  approved design (4 December 2026): one agent loop, profiles, router,
  permission tiers, task context, trust gate, escalation, platform layer,
  traces, build order.
- [docs/companion-code-map.md](docs/companion-code-map.md) — today's code
  against that design: each module's job, its functions, what it becomes,
  and where it already matches or conflicts. Code is named by file and
  function, not line numbers; update it when a phase moves code.
- [docs/COMPANION.md](docs/COMPANION.md) — notes on the current build.

Rules from the design: profiles never call OS code (only the platform layer
does); synthetic input stays in the Rust shell; controls are found again by
fingerprint, never by saved pixel positions.
