# Live gates run: install and operate (row 1908)

`tools/live_gates_run.py` is the scheduled entry that gives open-PR rows their `live_gates` values. One run calls `tools/gh_facts_collect.py --open` (with `--write` only when `--apply` is typed) for the repo `code` and then for `insyncalan/bifrost-2.0`, then `tools/live_gates_write.py --kv --facts FILE` once for each facts file of that run whose every value has `pr_state` `open`. It changes neither tool.

## What one run does

- Takes the lock `live-gates-run.lock` in `--state-dir`. A held lock: one line, `live gates run: another run holds the lock, nothing done`, exit 0, nothing started.
- Runs the collector for `code`, then for `insyncalan/bifrost-2.0`, with `--out-dir` `~/wo/state/gh-facts` (or `--out-dir`). A call that exits 2, raises or takes over 600 s is listed `NOT CHECKED: live gates run: collector for <repo> did not finish: <reason>`; the next call still runs.
- Prints `live gates run: <n> facts files of this run, <w> writer calls, apply <yes or no>`, then runs the writer for each facts file with every value having `read_at` not before the run start (cut to whole seconds) and `pr_state` `open`. An older or not open file is never given to the writer. A file that cannot be read or judged, a `read_at` more than 300 s in the future, mixed values (some open and of this run, some not) and two files for one ticket are listed `NOT CHECKED: live gates run: ...` and not written. A writer call takes at most 120 s: `NOT CHECKED: live gates run: writer for <file> did not finish: <reason>`.
- Every line a call prints is printed unchanged. Each call gets `BIFROST_WO` = `--wo-dir` (default `~/wo`) and that folder first on `PATH`, so `dume` is found.

The run is dry unless `--apply` is typed. `--apply` is passed to each writer call and nothing else is (no `--by`).

Exit codes: 2 when a collector or writer call exited 2, raised or timed out, when a facts file is NOT CHECKED (unreadable, mixed values, read_at in the future, duplicate ticket), or when `--state-dir` is missing or not a folder (`NOT CHECKED: --state-dir ... is not a folder`, nothing run); else 1 when a writer call exited 1; else 0. A collector exit 1 alone gives 0.

## Install (by hand; the tool installs nothing)

Print the line once:

    python3 tools/live_gates_run.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT

It prints a comment with `mkdir -p LOGS` (run it once by hand) and the line `5,20,35,50 * * * * flock -n STATE/live-gates-run.cron.lock timeout -k 10 1500 PYTHON CHECKOUT/tools/live_gates_run.py --state-dir STATE >> LOGS/live-gates-run.out 2>&1 || echo "NOT CHECKED: live-gates-run did not run or did not finish (lock held, timeout or error)" >> LOGS/live-gates-run.out`. The minutes are 10 before each feed minute 0, 15, 30, 45: a stored record is 600 s old at the feed, 1500 s after one missed run, under the 1800 s limit. The printed line never carries `--apply`.

The nine items for the installer:

1. Use a checkout kept on `origin/main` (`git fetch` then `git checkout origin/main`), named in the line by `--checkout`.
2. Use the python `wo/venv/bin/python` (the one that opens the KV) for `--python`.
3. Paste 1 dry run (no `--apply`) on the ticket before `--apply` is added, and wait for the go.
4. The installer is Jarvis or Wanda.
5. The printed line gets `--apply` added by hand after the go; the tool never prints it.
6. Removal is by deleting that line from the crontab.
7. The Dum-E reads the collector makes are REST reads.
8. A row with no open PR gets no per-PR read: the collector reads only PRs that a KV row names and that are open.
9. The installer tells Wanda when a Dum-E request is still pending after 10 minutes.

Set the requester name of the reads (`DUME_BY`) to a tool name at install, never another agent's name; the runner passes none. The line is installed only after row 1879 is done-checked, because each write adds a KV revision and the bucket keeps 10 per row.

## Staleness, run time and the dry run

- The cron runs every 15 minutes and the feed ignores gates older than 1800 s. ONE missed run leaves the stored record about 1500 s old: still shown. TWO missed runs, or one long run holding the lock, leave it about 2400 s old: the feed shows the gates `not checked` until the next good run.
- The worst-case run time (two collectors at 600 s each plus 120 s per writer call) is longer than the 15-minute interval, so a run can hold the lock past the next cron time; that next cron start then does nothing (held lock). Shorter timeouts or a 10-minute interval is an open question for the owner; this change sets neither.
- A dry run runs the collector without `--write`: one GET per read, no facts file, no KV write, no GitHub write. `--apply` passes `--write` to the collector and `--apply` to each writer call.

## NOT CHECKED

Not run against the live KV, GitHub or the tower crontab. That `dume pr list` gives a complete open list for both repos is not checked here. The requester name Dum-E sees under cron is not checked.
