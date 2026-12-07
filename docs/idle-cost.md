# Idle cost: what "always there" costs (phase 7.6, F30)

Oculiz waits in the menu bar / tray all day. This page says how its cost is
measured, the targets, and the numbers.

**Targets** (wake word on and off; the noise state has no target, its
numbers are reported):

| State | CPU (average) | Memory (peak, backend and its children) |
|---|---|---|
| Wake word off | < 0.5 % | < 250 MB |
| Wake word on, quiet room | < 2 % | < 650 MB |

CPU is per core, as Activity Monitor and Task Manager's Details tab count it
(100 % = one core busy). Task Manager's Processes tab shows a share of the
whole machine instead: multiply it by the number of cores to compare.

## 1. Measured by the script (no microphone)

`scripts/idle_cost.py` starts a backend of its own (a free port, a temporary
data folder, the fake brain, muted), waits 30 s after it is ready, then
samples every 5 s with psutil for 10 minutes a state:

- `off`: "Hey Oculiz" off.
- `silence`: wake on, fed generated near-silence through the test audio
  switch (`OCULIZ_TEST_AUDIO_FILE`, `backend/voice/fake_input.py`: only with
  the fake brain, never in a packaged build). No microphone is opened.
- `noise`: wake on, fed generated room noise (fan hum, typing, a door every
  ~25 s, distant voices every ~15 s), the same every run.

```
.venv/bin/python scripts/idle_cost.py --state all          # 10 min each, ~32 min
.venv/bin/python scripts/idle_cost.py --startup            # what loads at start-up, step by step
```

It reports CPU and RSS (average, p95, peak), and each process's own memory:
on macOS `phys_footprint` (what Activity Monitor's Memory column shows; it
counts compressed memory, which RSS leaves out, so on a Mac short of memory
RSS reads low while the models are still loaded), on Windows private bytes,
on Linux USS. On macOS it also reports wakeups a second (what Energy Impact
weighs besides CPU). Results go to `eval/results/<date>-idle-cost-<label>.json`.

CI (`.github/workflows/idle-cost.yml`) runs `off` and `silence` for 3
minutes each on Linux and Windows, for pull requests that touch the voice
code, the wake word, `backend/main.py`, the script or the requirements, and
fails above the targets.

## 2. On the installed app, with the real microphone

Use the installed Oculiz (not a source run). Close every Oculiz window (it
stays in the menu bar / tray). Don't use the computer during each 10-minute
wait: no typing, no music, no video. Do the three states in this order.

| State | Set up |
|---|---|
| A. Wake off | Settings → Companion → turn **"Hey Oculiz"** off. Close the window. |
| B. Wake on, quiet | Turn "Hey Oculiz" on. Close the window. A quiet room. |
| C. Wake on, noise | As B, with talk radio or a podcast playing quietly from another device (a phone) about 1 m away. Not on this computer. |

For each state: wait 2 minutes, then watch for 10 minutes and write down the
numbers below about once a minute (or note a typical value and the highest).

### macOS: Activity Monitor

1. Open Activity Monitor (Applications → Utilities). View → All Processes.
2. Type `oculiz` in the search field. You'll see **Oculiz** (the app) and
   **oculiz-backend** (two lines: the launcher and the backend itself).
3. **CPU tab:** the % CPU of each line. Add them up.
4. **Memory tab:** the Memory column of each line. Add them up.
5. **Energy tab:** Energy Impact and "12 hr Power" of Oculiz (the backend is
   counted under the app there). Also note "Preventing Sleep" (should be No).

### Windows: Task Manager

1. Ctrl+Shift+Esc, More details.
2. **Processes tab:** under *Background processes*, find **Oculiz** and
   **oculiz-backend** (two entries: the launcher and the backend).
3. Note CPU (this tab shows a share of the whole PC; also note the number of
   cores from the Performance tab → CPU → Cores), Memory, **Power usage** and
   **Power usage trend** for each.
4. For per-core CPU like the targets: the **Details** tab, right-click a
   column header → Select columns → CPU time; or note the Processes tab value
   and the core count and we'll convert.

### What to send back

| State | CPU (typical / highest) | Memory (typical / highest) | Energy Impact (Mac) or Power usage (Windows) | Anything odd |
|---|---|---|---|---|
| A. Wake off | | | | |
| B. Wake on, quiet | | | | |
| C. Wake on, noise | | | | |

Add the computer (model, memory, cores) and the Oculiz version.

## 3. Real wake-word clips

The baseline uses synthetic clips (`tests/wake_clips/`, made with the
natural voice). Recordings of a real voice make it honest: record **10
clips**, 5 saying "Hey Oculiz" (two of them going straight on: "Hey Oculiz,
what's on my screen?") and 5 that must **not** wake it (everyday sentences,
"Oh, cool", "Hey, can you pass me the salt?", "I bought an Oculus headset").

- **Format:** WAV, 16 kHz, mono, 16-bit, 2–8 s each, with about half a
  second of room sound before and after.
- **Names:** `wake-01.wav` … `wake-05.wav` (says "Hey Oculiz") and
  `other-01.wav` … `other-05.wav` (doesn't).
- **Where:** `tests/wake_clips/real/`. `tests/wake_clips.py` picks them up
  when they're there and reports them on their own line.
- **Recording:** Voice Memos or QuickTime on a Mac, then convert:
  `afconvert -f WAVE -d LEI16@16000 -c 1 in.m4a wake-01.wav`. Windows: Sound
  Recorder, then `ffmpeg -i in.m4a -ar 16000 -ac 1 -sample_fmt s16 wake-01.wav`.
- Use your normal distance from the laptop's microphone. Only your own voice,
  nothing private said: they are committed to the repository.

## 4. Results

### What loads at start-up (macOS, before step 5)

`scripts/idle_cost.py --startup`, a fresh Python, signed out, fake brain.
RSS counts the model files macOS maps in (shared, reclaimable); USS is the
process's own memory. Each row is the change that step made.

| Step | RSS | USS | Time |
|---|---|---|---|
| Python | 29 MB | 21 MB | — |
| `import backend.main` (the app, routes, libraries) | +42 MB | +37 MB | 0.45 s |
| Companion platform `warm_up()` (macOS: imports ApplicationServices) | +27 MB | +5 MB | 0.56 s |
| Connected apps `statuses()` (signed out: nothing) | 0 | 0 | 0.00 s |
| Connected AIs `registry.connected_tools()` | +0.1 MB | +0.1 MB | 0.00 s |
| Guest pass `ensure_guest()` (only reads the sign-in) | 0 | 0 | 0.00 s |
| Automations `start_scheduler()` | ~0 | ~0 | 0.20 s |
| Whisper base (faster-whisper, int8) | +311 MB | +44 MB | 1.0 s |
| Whisper's first transcription | +55 MB | ~0 | 0.5 s |
| System voice worker | ~0 | ~0 | 0.00 s |
| Natural voice (Kokoro int8) | ~+220 MB* | +93 MB | 1.2 s |
| Natural voice, first sentence | ~+20 MB | +1 MB | 0.3 s |

\* On this 8 GB Mac, macOS compressed Whisper's pages while Kokoro loaded,
so RSS dropped in that row; Kokoro alone measured +222 MB RSS in a fresh
process. Signed in, connected apps ask the server once (not measured here:
no paid or account calls from a test).

### Idle, 10 minutes a state (macOS, M-series, 8 GB, before step 5)

`eval/results/2026-12-07-idle-cost-p76-before.json`. Footprint is what
Activity Monitor shows; RSS reads low here because macOS compresses an idle
process's memory on a Mac short of it.

| State | CPU avg | p95 | peak | Footprint avg | peak | RSS peak | Wakeups/s | Wakes |
|---|---|---|---|---|---|---|---|---|
| Wake off | 0.19 % | 0.20 % | 0.80 % | 356 MB | 356 MB | 33 MB | 21.5 | — |
| Wake on, silence | 1.26 % | 1.70 % | 1.90 % | 373 MB | 373 MB | 38 MB | 57.6 | 0 |
| Wake on, noise | 30.8 % | 202 % | 355 % | 420 MB | 601 MB | 480 MB | 60.0 | 0 |

Against the targets: wake off meets CPU (0.19 % < 0.5 %) but not memory
(356 MB footprint > 250 MB: both voice models are loaded even with the
wake word off; step 5 loads them on first use). Wake on, silence meets both
(1.26 % < 2 %, 373 MB < 650 MB). Noise has no target: every keyboard run,
door and distant voice that clears the energy detector runs Whisper (2–3 s
of audio, 4 threads), which is the always-on cost to fix next (the gate,
after your OK).
