# Manual checks B1 to B9: Autopilot in your own browser (PR B, uix/own-browser)

Before: Settings → Tasks on screen → turn on **"Let Oculiz do tasks on screen"** (H1: Autopilot always uses your own
screen; the "Use my own browser" row is gone). Use made-up content and a test page only (`<PAGES>/…` or a public video site); never a real account.

| # | Mac (Chetan) | Windows (Shahbaz) | Should happen |
|---|---|---|---|
| B1 | Chrome as the default browser. Type `play spider man trailer on youtube`. | Edge as the default. Same. | The page opens in **your** Chrome or Edge (a tab, not a new Oculiz window), the "Oculiz is driving" bar shows over it, and it clicks a result. On Windows today: "I can only drive … so I'll use Oculiz's window." and Oculiz's window (the UIA page read is the follow-up); note it. |
| B2 | Then `play the latest`. | Same. | It carries on in the same tab. Nothing else opens. |
| B3 | While it drives, click another app. | Same. | It pauses; the away card asks carry on / stop. Your other app is never touched. |
| B4 | Switch to another tab in the same browser while it drives. | Same. | It pauses (the tab changed). Carry on: it goes on in its own tab only after you switch back. |
| B5 | On `<PAGES>/login.html`, click into the Password box yourself, then let it go on. | Same. | No key, scroll or typing goes into the password field (the shell refuses while a secure field is active). |
| B6 | Safari as the default browser; repeat 70. Then Firefox; repeat 70. | Firefox; repeat 70. | Safari: as 70. Firefox: "I can only drive Safari, Chrome, Edge, Arc or Brave in your own browser, so I'll use Oculiz's window." |
| B7 | After a run, quit Chrome and reopen it; use a screen reader or VoiceOver for a moment. | — | Chrome behaves as before: Oculiz put AXManualAccessibility back when it let go (the trace says it was set, nothing more). |

| B8 | Run a task on a page whose title changes by itself (a Gmail-like unread count or a timer in the tab title). | Same. | Known risk: a title that ticks may pause the task as if you'd switched tabs. Note how often; carry on should go on. |
| B9 | Mid-task, let a tier-3 card show (e.g. a Buy button on `<PAGES>/checkout.html`). | Same. | The card is Oculiz's own overlay: it must not count as "another window" (no away card). |

Trace for B1 to B9: `browser` {mode yours|own, setting, bundle}; URLs only as their host.
