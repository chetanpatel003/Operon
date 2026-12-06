# Oculiz 0.11.0

The on-screen companion has been rebuilt from the inside, since 0.10.8, so
that it guides more safely and more reliably. Most of the change is under
the hood; these are the parts you'll notice.

## Runs on Oculiz AI

Oculiz 0.11.0 runs on Oculiz AI only: sign in and everything works, with no
API keys to manage. "Connect AI" (your own OpenAI, Claude, Gemini,
OpenRouter or Ollama) is hidden in this version, and Oculiz never falls back
to a key of your own. If you saved keys in an earlier version, they stay
where they are, unused and untouched. When Oculiz AI is busy or you've
used today's allowance, Oculiz says so. Background jobs run on Oculiz AI too.

## What's new

- **It checks every step.** After you click what Oculiz pointed at (or
  press Done), it looks again before moving on. If nothing changed, it
  shows the same step again and says "That didn't seem to take."
- **It notices when you go elsewhere.** If you spend a few seconds in
  another app in the middle of a walkthrough, Oculiz asks whether to carry
  on from where you are or to go back. It never switches apps for you.
- **It notices a step done another way.** If you did the step with the
  keyboard or another route, it moves on instead of insisting on its click.
- **Faster steps.** When a step's control is plainly on screen, Oculiz
  points at it straight away, without asking the AI. If a button moved,
  it finds it again.
- **"Do it for me" tries harder, then hands over.** Oculiz tries up to
  three ways to press a button or fill a field (accessibility, a click,
  the keyboard), checking each. If none works, it rings the control and
  asks you to click it. Saved skills now type into fields the same
  careful way.
- **Sign-in, codes, payment and CAPTCHAs stay with you.** Oculiz stops and
  hands these to you. It never types into a password field.
- **It asks before anything you can't undo.** Sending, deleting, paying
  or submitting always shows a Confirm card first, in walkthroughs and in
  background jobs. "Undo that" takes back the last copy or typed value.
- **Background jobs stay within what you asked.** A job only acts on what
  your request (and your later follow-ups) allows. Text from a web page or
  file can never give it new permissions.
- **Tasks are remembered for a while.** A walkthrough you leave can pick
  up where it was for 15 minutes, even after a restart.
- **A local turn log** (`logs/companion-trace.jsonl` in Oculiz's data
  folder) records how each answer went: timings, models and costs. It
  holds nothing you typed or said and no screenshots, and it is never
  uploaded.

## What doesn't work yet

- **Acting agents are off.** Background jobs research, write and use your
  connected apps (always asking before they send or change anything), but
  they don't operate other apps on your screen.
- **Windows is untested since the platform rebuild.** This release was
  built and tested on macOS. The Windows code is there and compiles, but
  nobody has run it on a Windows PC since then.
- **Guide accuracy is still below our target.** On our 30-task test set,
  the best live run so far finished 17 of 30 tasks correctly (Gemini
  Flash-Lite). The target is 85%. The test set's screens after the first
  step are drawn, not recorded, so they're simpler than real apps.
- **Web search in background jobs** needs an OpenRouter key, so on Oculiz
  AI a job reads pages it's given (or finds) directly instead.
- **Optional thinking setting.** A setting for how much Gemini thinks on
  screen questions exists but is off and not yet in the Settings window.

## For developers

- Version 0.11.0 in `src-tauri/tauri.conf.json`, `src-tauri/Cargo.toml`
  and `backend/version.py` (served as the backend's API version);
  `tests/test_version.py` keeps them in step.
- The Guide eval: `tests/guide_eval.py` (see `docs/guide-eval.md`).
