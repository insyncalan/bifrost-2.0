# Head source for row branches (row 2143)

`tools/head_source.py` reads the live head sha of the branch `row-<ticket>` for each ticket given, through Dum-E only (READ op `commit.get`). It writes nothing: no file, no ledger row, no GitHub write, no direct gh call. The pure part is `engine/bifrost/head_source.py`; `entry_for_stage2` hands the sha to the entry check as its `head`.

A branch that does not exist, an unreadable Dum-E answer or a sha that is not 40 lowercase hex is `NOT CHECKED: ...` for that ticket only; the other tickets are read as before. No sha is invented.

## Run it dry (tower python, needs `~/wo/dume_cli.py`)
    python3 tools/head_source.py 2082 2115 --repo insyncalan/bifrost-2.0

One JSON line per ticket: `{ticket, branch, sha, note}`. Exit 0 every sha read, 2 at least one NOT CHECKED.

## NOT wired
Helper and CLI only, NOT connected to pickup_path or cron. No cron line is made or installed by this row, and 2128 is not changed.
The sha read is the head of branch `row-<ticket>` (not the main sha used by entry_check head).
`as_head_reader(runner, repo)` is the hook for build_results (row 2128) once that merges: it returns `head_reader(ticket, row)` -> 40-hex sha, or None (NOT CHECKED there).
Only Dum-E status `done` is a read (as daily_cut.py:56); `noop` is NOT CHECKED. The request is `commit.get` with payload `{"ref": "row-<ticket>"}` (as daily_cut.py:53-55).
The live Dum-E `commit.get` on insyncalan/bifrost-2.0 is NOT CHECKED (the local ~/wo/dume_queue.py REPOS refuses the repo name; tools/pickup_inputs.py:35 says a probe showed the long form works for pr.list/pr.diff). The requester `head_source` also needs the Dum-E allow rule for `commit.get`.

## Row 2145: entry_check reads the row-branch head (injected reader)
`entry_check(facts, head_reader=None)`: a row whose facts carry a `branch` is checked on that branch's head. `head_reader(ticket, facts)` returns a 40-hex sha or None; `head_source.as_head_reader(runner, repo)` fits it. The result's `head` (and `branch_head`) is that sha, so BUILD_ENTRY_CHECKED echoes the branch head.
No reader, None, a raise or a sha that is not 40 lowercase hex = failing check `branch_head`, "NOT CHECKED: ...", reason blocked, for that row only. A row without `branch` (key absent or `None`) is unchanged and never read; a `branch` that is present but not a non-blank string (`''`, whitespace, `0`, `False`, a number, bytes, list, dict) is `branch_head` NOT CHECKED and the reader is not called; queue rows ahead of the ticket are not read. The reader writes nothing; no KV writer is added.
Still NOT wired: `tools/pickup_path.py` does not put `branch` in the facts and passes no reader, so the live pickup tick and the cron line behave as before. Wiring the live reader is a later step.

## Row 2143: build_results wired (opt-in flag)
`tools/build_results.py --head-source` makes the build_results head_reader the live source (`as_head_reader(live_reader(), repo)`, Dum-E `commit.get`, read only), so a stage 2 row with a `row-<N>` branch and no PR gets its head. Without the flag the reader stays None (unchanged). `--print-cron ... --head-source` prints the cron line with the flag; the line is printed, never installed by this repo.
Tower part (NOT done here, for Jarvis): put the printed line in the tower crontab (dry, no `--write`), confirm `~/wo/dume_cli.py` and the Dum-E allow rule for `commit.get` (requester `head_source`), run once and read a head for a stage 2 row; `build-results.json` does not exist on the tower until a person adds `--write`.
