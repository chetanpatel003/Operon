# Findings for phase 9.1

## F101: a list shown earlier in the same task should count as "shown"

**Today (phase 9, F97b, `backend/companion/terminal/seen.py`).** A Files change
runs without a card only if the user named its target or was shown it. "Shown"
covers the reads of the current request, plus what the last request opened or
changed, its picker's other rows, and the file selection. A list or search
result from an earlier request doesn't count, so "show me my PDFs" followed by
"delete the second one" gets a card.

**Wanted.** Lists and pickers shown earlier in the same task also count: what
EARLIER stands for, within the 15-minute task window. Lists from older tasks
don't count.

**Keep.**
- Memory only, never written to disk or the trace (as `files_last` is).
- Only what was really put in front of the user: rows a pipe or filter cut off
  were not shown.
- A name from the prompt's worked examples (`XX_…`) still always gets a card.
- The other gate rows still apply (traced to a file's text, not the kind the
  words named, outside what was asked).

**Note for whoever builds it.** A Files task currently ends when the next
request starts, so "the same task" across requests has to be defined first
(`tasks.Store.end`, `FILES_RECENT_S` is 10 minutes today).

**Tests to add.** List, then a follow-up delete of a listed file: no card. The
same after 15 minutes, or after a different task: a card. A file cut off by
`head -1`: a card.
