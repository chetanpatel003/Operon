# Changes pushed to main on 21 Dec 2026 (for review)

These seven commits went straight to `main` (56c1f93 -> ff5c353) on Shahbaz's instruction, so they had no pull
request. This note is the place to review and discuss them. `git checkout main && git pull` already has them.

## 3c597de: launch cleanup

- **Two kinds of AI only.** The model pickers (app composer, Settings, orb) offer **Oculiz AI** and the user's own
  connected AIs. The single Oculiz/Cloudflare models (Llama, Qwen, Granite, GPT-OSS...) are no longer offered; an
  older saved pick of one counts as Oculiz AI. "Switch to Llama" is no longer a model switch.
  Files: `backend/companion/brain.py`, `backend/companion/routes.py`, `backend/hub.py` (`/api/models/catalog`
  returns no single models), `backend/companion/engine/model_switch.py`, `frontend/models.js`, `frontend/app.js`,
  `frontend/companion.js`, `frontend/index.html`.
- **Connect Apps without "Pro".** A plain Connect button for everyone; the Pro button, Pro card and "See Pro" nudge
  are gone. The server still allows connecting only for Pro accounts; a refused connect now says "Connecting apps
  isn't switched on for your account yet." (`frontend/apps.js`, `frontend/apps.css`,
  `backend/connected_apps/service.py`). Opening Connect Apps to every plan needs a worker change and deploy.
- **Skills and Memory off for launch.** `skills.ENABLED = False` and `memory.ENABLED = False`:
  - orb Teach button, teaching pill and "Save this as a skill?" removed; the Experts page's skills band and
    "Learn from my work" removed; Settings > Memory removed;
  - `/api/skills*` and `/api/memory*` answer 404 (middleware in `backend/main.py`);
  - "watch me" and "run my ... skill" are ordinary requests (`router_rules.py`, `session.py`);
  - nothing is learned from messages and no memory or writing style goes into a prompt.
  The stored code is kept; its tests switch it on with the `skills_on` fixture or a `monkeypatch` of `ENABLED`.
- New tests: `tests/test_launch_cleanup.py`. Updated: tests that relied on Skills, Memory or the Oculiz "Gemini"
  fallback for "switch to gemini".

## The six live-test fixes (3d58998 .. ff5c353)

- `3d58998` A link only asks when its words commit; a "no" on any card ends the task; "open X on Wikipedia" opens X.
- `037b24a` Oculiz's own window is known by its app name, never a window title; one slow AI reply is asked again.
- `fcc10a1` First-word limit 15 s (was 6 s, set for Gemini; Haiku's p90 is ~9.6 s).
- `eff7a7b` In a task that sends, picking the chat or contact never asks (superseded in part by ff5c353).
- `072c262` Files does only its own step and never speaks for the rest; a task may spend ~20 looks (credit cap 60).
- `ff5c353` Only the recipient's own chat is exempt in a send task; every other button asks again (F19 kept).

## Tests

Full suite run in four parts on Windows: every remaining failure is one that already failed on main before
(0o600 trace tests, e3_routines, e5_mcp, t4_ui doctor, files_terminal_eval ps04/ps11, f115, part_c_intent,
login_note, web_driver x2, terminal_props `.ENV`). Not yet run on a Mac.

## Found while testing (not fixed here)

- The debug log's saved screenshots (`logs/debug-images/*.jpg`) are corrupted (garbled colour blocks). The pictures
  sent to the models are fine (no live reply ever mentions a broken picture); only the saved copy is broken.
