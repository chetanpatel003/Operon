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

## F102: a Files turn had no overall time limit (fixed, branch companion/f102-files-deadline)

**Seen (8 December 2026, the Mac build of 59e0f47).** "give me the disk analysis"
showed "Mulling it over" with no line. The model answered in 1.5 s with two
commands: `df` (it ran) and a size read of the home folder, which walked all of
~/Library in-process. Two such walks used about 91 s of CPU each and ran on
after Stop: `TURN_S` was checked only between rounds, and Stop only between
commands.

**Now.**
- One clock per Files turn (`engine.TURN_S`, 60 s; time a card waits for the
  user isn't counted, `act.CONFIRMS.waited()`), over the model call
  (`asyncio.wait_for`) and every command; each command at most
  `engine.COMMAND_S` (20 s).
- Reads run through `act._stoppable_read`: their own Stop event and the
  command's deadline (`platform/walk.Limits`), checked by the walk at each
  folder. The walk hands back what it had (`partial`: stop or time). The
  turn's task being cancelled also sets the Stop, so no walk outlives its turn.
- Out of time: "That was taking too long, so I stopped." then what it had
  ("Here's what I had so far: … uses at least …", or the changes made and
  "Undo takes it back.", or "Nothing changed.").
- Stop during a read: "Stopped. Nothing changed." once (F93), within about
  half a second.
- Changes stop between files, never in the middle of one (`files_loop.apply`).
- Size scans (`platform/walk.py`): allocated size (st_blocks; size on disk on
  Windows), hard links once, bundles one item, links never followed, other
  volumes skipped; ~/Library (AppData on Windows) and the Trash left out
  ("Library (app data) isn't counted."); a folder it can't read is skipped and
  counted ("Couldn't read 1 folder."). Searches walk the same way.
- A read past 1.5 s (`engine.STREAM_AFTER_S`) shows the progress card with Stop;
  each folder's line appears on it as it is counted.
- "give me the disk analysis" (and "disk usage", "what's taking up space on my
  disk"…): the rules fast path, `oculiz health disk` (P5 `disk_report`): free
  space and the 10 biggest folders in home. No cache (that's 9.1's live index).
- Trace: the round's verbs, Oculiz AI's HTTP status and `files_pin`; each read's
  ms and partial reason. No paths, no prompt text.

**Tests.** `tests/test_f102_deadline.py` (a to g, each fails on 59e0f47),
`tests/test_f102_walk.py`.

## F103: test runs could reach outside hosts (fixed, branch companion/f102-files-deadline)

**Seen.** F102's first smoke run fetched the speech model from huggingface.co
(the backend's start-up load, with an empty temp home). Turning the block on
also showed the suite's `GET /api/capabilities` test fetching OpenRouter's
public model list.

**Now.** The home guard (`tests/home_guard.py`) sets HF_HUB_OFFLINE=1 and
TRANSFORMERS_OFFLINE=1, and its audit hook stops any name lookup or
connection to a host other than this computer (127.0.0.0/8, ::1, localhost,
Unix sockets), failing the test with the host named
("home guard: network blocked: huggingface.co (socket.getaddrinfo)"). The
suite (conftest), both Files eval runners and the Guide eval (`net_guard`)
turn it on; a live eval adds exactly the Oculiz AI server's host. conftest
stubs OpenRouter's catalogue fetch. When the app loads speech models is
unchanged (F30, 7.6). The hook sees this process only; programs a test
starts are covered by the guard's program list.

**Tests.** `tests/test_home_guard.py` (huggingface.co by socket and by
urllib, an outside address, localhost still reachable, a live run's one
host, every eval runner turns it on).
