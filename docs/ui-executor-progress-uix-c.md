# UIX-C progress (Data and recipes)

Branch `feat/uix-c-data`, worktree `~/Desktop/Operon-uix-c`, test port 7853. Baseline on main after PR #16:
4550 passed, 136 skipped, 0 failed. Run tests with the main repo's venv from this worktree:
`/Users/chetanpatel/Desktop/Operon/.venv/bin/python -m pytest tests/`.

## Decisions (Chetan, 9 December 2026)
- Profile values live in `<data dir>/autopilot_profile.json` (0600, atomic), never in settings.json. Only the switch
  `autopilot_profile_enabled` (default off) is in settings, written with `settings.save_raw` (no settings.py change:
  the generic save drops it, so only a click-only route can turn it on).
- The flight parser fails closed: if the page doesn't parse, "couldn't read the results" plus the link, never a
  guessed price or flight. The real site is not opened in this session.
- TaskLog, UseLog and Asker protocols (and fakes) are in `autopilot/protocols.py`; UIX-Z connects them.
- Places need IATA codes (table incl. Hinglish and old names); an unknown place asks. Dates: `today` is passed in (IST);
  a day with no month means the next such day; "parson" is the day after tomorrow; a past or ambiguous date asks.
- Logging: a use logs the field NAME, task and time, never the value.

## Steps
1. Profile and approval: DONE (`profile_data.py`, `protocols.py`, `tests/test_uix_c_profile.py`, 72 tests).
2. Places, dates, link builder, link ownership (F117): DONE (`recipes/places.py`, `dates.py`, `links.py`, `tests/test_uix_c_links.py`, 75 tests). Notes: "kal" is tomorrow; a month+day with no year within the last 14 days asks "has passed" (older ones roll to next year); a date over a year away asks; `check_link` re-reads a link and compares it with the user's words, it never trusts a label.
3. Flight recipe and answer card (F121, F122): DONE (`recipes/flight.py`, `answer_card.py`, `tests/test_uix_c_flight.py`, fixtures in `tests/fixtures/uix_c/`, loader `tests/uix_c_pages.py`). The parser is strict: every card with a ₹ price must give airline, times, duration, stops and one price, or the page is "unreadable" (link returned, no guess). Book is offered only when every shown flight has its own button; `book_step` is always Tier ASK and only picks the flight. The results text format is my hand-written guess at Skyscanner's: the real page is untested (manual check below).
4. Search-site recipe: DONE (`recipes/search_site.py`, `tests/test_uix_c_search_site.py`, 16 tests). Known sites only (`links.SEARCH_SITES`); an unknown site asks. Its card offers only Search again.
5. Full suite 4738 passed, 136 skipped, 0 failed (baseline 4550/136/0; +188 tests, all UIX-C). Smoke check: backend on port 7853 with the fake brain and a temp data folder answered /api/edition with the token and 401 without. PR opened into main; not merged.

## For UIX-Z
- Connect `TaskLog` to tasks.py (entry kind `profile_approval`, fields names only), `UseLog` to the trace/What Oculiz did,
  `Asker` to the confirm card. Call `profile_data.fill()` at the typing step (after Check allows a `type`), and
  `Approvals.end_task(task_id)` when a task ends or is cancelled. Put `profile_data.prompt_section()` in Decide's prompt.
- The Settings row for `autopilot_profile_enabled` (click-only) belongs to UIX-A's Settings work: `profile_data.set_enabled`.

## Manual check (one real flight search, with Chetan's OK; for UIX-E and UIX-Z)
Not run here. With Autopilot on, ask "flights from Delhi to Mumbai on <a date>" once in the real Oculiz browser window:
the link opens pre-filled, the cheapest few results read correctly (compare to the page by eye), the card offers only
Book and Search again, Book asks first. Note whether Skyscanner shows a CAPTCHA (it should hand over to the user).
