# keeper_off run sheet: `tools/keeper_off.py` steps A to D (`--run`), E to H (`--go`), I (`--rollback`) (row 1825)

Run sheet for the tool. The steps and their gates are in `docs/keeper-off-runbook.md`; this file only says what to type and what the tool prints.
Every line below was read in `tools/keeper_off.py`, `tools/keeper_off_env.py`, `tools/make_rows.py` and `engine/bifrost/cutover.py` on origin/main (head e3210d9).
NOT CHECKED = not run here: the live tower crontab, the live ledger, the live NATS bucket, a real `--run` on the tower.

## What runs and what does not

- `--run` runs steps A to D with the real adapters. Steps A, C, D only read. Step B writes one file and its md5 file under the state folder, never over an existing one.
- Steps E to I (Keeper off, `--apply`, verifier, first checks, rollback) need Alan's go, not run by this runbook. The tool has real adapters for them, used only with `--go "<text of Alan's word>"` (E to H) and `--rollback --go "<text>"` (I), both with `--ts N` (and `--expect N` for `--go`). Without `--go` nothing past step D runs, and the plan without any flag writes nothing. `--go` and `--rollback` REQUIRE `--kv` and REFUSE `--db` (the sqlite ledger is not used on a live apply): `keeper_off: REFUSED: --go and --rollback need --kv and do not take --db (the sqlite ledger is not used on a live apply); nothing was run.`, exit 2, nothing runs. The dry plan and `--run` still work with or without `--kv`.
- The record of the run is a file `<state-dir>/keeper-off-record-<ts>.jsonl`: one JSON line `{"step","result"}` appended as each step finishes (the last line of a step wins). A re-run with the same `--ts`, also in a new process, skips the steps recorded `ok` and resumes at the first step not recorded ok; it prints `keeper_off: resuming after step X: steps recorded ok: ...` first. A record line that cannot be read stops the run: `keeper_off: NOT CHECKED: RecordUnreadable: record file unreadable: <path> (...)`, exit 2, nothing runs.
- Step F is never run again once its record says `ok` or `already_applied`, or says `started` with no result (the process died inside the apply): that stops as `not_checked`, check the ledger by hand.
- Times in the output are Dubai time (UTC+4), format `DD-MM HH:MM Dubai`.

## Before you start (hand steps, outside the tool)

Run from the repo root of a bifrost-2.0 checkout on the tower. `--engine-dir` defaults to `engine` and is the cwd of the cutover, so `--rows` is a path relative to `engine/`.

```
cd ~/bifrost-2.0
git fetch origin main
```

Step A reads `git log origin/main --oneline` and does not fetch itself, so fetch first. Step A is satisfied by a commit subject that contains each id (case free): W9-4a, W9-4b, W9-4c, W9-4i.

## Dry run: print the steps, touch nothing

```
python3 tools/keeper_off.py
```

Expected output (exit 0, verified by running it):

```
keeper_off: DRY plan (no flag writes anything). Steps:
 A. Blockers W9-4a, W9-4b, W9-4c, W9-4i are on origin/main (git log origin/main --oneline)
 B. Keeper cron lines saved under the state folder with their md5 beside them (never overwritten)
 C. Both feed cron lines present (clark-plan run-feed.sh, clark run-feed-clark.sh), each last log line exit 0
 D. Cutover dry run against rows.json (no --apply): exit 0 and the printed count equals --expect
 E. Keeper off: state/dume-keeper-inside.json enabled false (old file saved), no keeper.py in ps, keeper-state.json mtime stopped
 F. Cutover --apply, once: exit 0, created = rows; a second run is refused and recorded
 G. Tower ledger_verify.py: I18 and I21 retired, then run; a failing invariant is named
 H. First checks: drift check with not_checked empty, one shadow_daily, one test ticket moved one stage
 I. ROLLBACK: stop the new board writer by hand first, then restore saved cron lines; this tool stops no writer; events stay in ledger
Nothing past step D runs without --go with the text of Alan's word.
```

## How rows.json is made (tools/make_rows.py)

Needs a rows list (`rows-in.json`) and the merged PRs (`merged.json`). The tool does no gh call and no network call itself.
Commands (from the make_rows.py docstring; the tower `ledger.py list --json` line is NOT CHECKED here, the tower is not read):

```
python3 ~/wo/ledger.py list --json > rows-in.json
gh pr list -R insyncalan/clark --state merged --base main --json number,title,mergedAt,body --limit 1000 > merged.json
python3 tools/make_rows.py --rows-in rows-in.json --merged-in merged.json --out engine/rows.json
```

- `--rows-in` accepts `[{"ticket","title"}]` or the ledger shape `{"rows":[{"row","title",...}]}` (row = ticket).
- `old_merged` is true for a ticket that a merged PR names as `Row <ticket>` (exact id) at the start of its title or in the first line of its body.
- Output on success (exit 0): the file `engine/rows.json` `[{"ticket","title","old_merged"}]`, a side file `engine/rows.json.merged.txt` (`ticket -> PR numbers`), and one line:

```
rows=N old_merged=M
```

- N is the number to give to `--expect`.
- Exit 2 = NOT CHECKED, nothing written, line `NOT CHECKED: <reason>` on stderr: unreadable input, a duplicate or empty ticket, or `--out` (or its `.merged.txt`) already exists. It never overwrites.

## Run steps A to D

Use one `--ts N` (a number, the timestamp the cutover stamps) and the `--expect N` from the `rows=N` line. `--ts` also names the step B file: `keeper-cron-<ts>.txt`.

```
python3 tools/keeper_off.py --run --expect N --ts TS --state-dir ~/wo/state --rows rows.json
```

Row 2336: the sqlite path is gone. `--run`, `--go` and `--rollback` need `--kv` (without it: `keeper_off: NOT CHECKED: --kv is required (the SQLite --db path is retired, row 2336); nothing was run.`, exit 2) and `--db` is refused (`REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written`, exit 2). Step D checks the live KV ledger (dry, `bifrost.cutover --kv`); `--kv` with `--db` prints `REFUSED: --kv reads the live KV; --db is not used with it` and exits 2):

```
python3 tools/keeper_off.py --run --kv --expect N --ts TS --state-dir ~/wo/state --rows rows.json
```

After the steps it prints one line per step: `<step>: <status> | <seen> | <command> | <time>`. Status is `ok`, `refused` or `not_checked`.

## Step A

Blockers on main. Reads `git log origin/main --oneline` in `--repo` (default `.`).

- ok line: `A: ok | all four on origin/main: W9-4a, W9-4b, W9-4c, W9-4i | git log origin/main --oneline | <time>`
- refused (exit 1): `A: refused | not on origin/main: <missing ids> | ...`. The run stops at A.
- A git failure (non-zero exit) is recorded `not_checked` and the run stops.

## Step B

Saves the `keeper.py` lines of the tower `crontab -l` to `<state-dir>/keeper-cron-<ts>.txt` and writes `<state-dir>/keeper-cron-<ts>.txt.md5` (`<md5>  <path>`). The write refuses an existing file and any path outside the state folder.

- ok line: `B: ok | path <state-dir>/keeper-cron-<ts>.txt md5 <md5> | crontab -l (tower), keeper.py lines | <time>`
- Already saved and the md5 still matches: `B: ok | already saved: path ... md5 ...`.
- not_checked: no `keeper.py` line in the crontab, or `saved file <path> no longer matches its md5`.

## Step C

Both feed cron lines are live (not commented out) and the last log line of each feed says `exit 0`. Lines looked for: `run-feed.sh` (clark-plan) and `run-feed-clark.sh` (clark). Logs read with `tail`: `~/bifrost-shadow-v2/logs/feed.out` and `~/bifrost-shadow-v2/logs/feed-clark.out`.

- ok line: `C: ok | both feed lines present, both last log lines exit 0 | crontab -l (tower), feed lines and last feed log line | <time>`
- not_checked: `feed line missing: <script> (<repo>)`, or `<repo> last log line: '<line>'` when it does not contain `exit 0`.

## Step D

Cutover dry run, never `--apply`. The tool runs `python3 -m bifrost.cutover <rows> --ts TS --expect N --kv` in `engine/`.

- ok line: `D: ok | exit 0, count N = expect N | python3 -m bifrost.cutover rows.json --ts TS --expect N --kv | <time>`
- not_checked: exit not 0, output that is not JSON with `rows`, or `rows` different from `--expect`. The cutover itself exits 2 with nothing written on a bad list or an `--expect` mismatch.
- With `--kv`: ok needs exit 0 and a last output line `dry run: <moved> moved, <same> already at 0, 0 not checked, 0 refused` with moved + same = `--expect`. Exit 1 from the cutover is recorded `refused`; any other failure is `not_checked`. NOT CHECKED here: a real `--kv` run (needs the live NATS bucket).

## Exit codes of `--run`

- exit 0: steps A to D all `ok`. The run then stops at step E because no `--go` is given.
- exit 1: a step is `refused` (step A with a missing blocker, or step D with `--kv` when the cutover exits 1).
- exit 2: NOT CHECKED. A step is `not_checked`, or the arguments are wrong, or the env could not be built. Nothing past the failing step ran.
- The tool stops at the first step that is not `ok`. Fix the cause and run it again.

Lines the tool prints with exit 2 (exact text):

```
keeper_off: NOT CHECKED: the real adapters need --run with --expect N and --ts N; nothing was run.
keeper_off: NOT CHECKED: --go needs the text of Alan's word, --expect N and --ts N; --rollback needs --go and --ts; nothing was run.
```

The first is printed for `--run` without `--expect` or `--ts`, and for `--expect` or `--ts` given without `--run`; the second for `--go` or `--rollback` with an empty go text or a missing `--ts` (or `--expect` for `--go`).

Exit codes of `--go`: 0 steps A to H all ok; 1 a step refused; 2 a step not_checked or already_applied, or a bad argument.

## Step E2 and step E: board stop, then Keeper off

needs Alan's go, not run by this runbook. Order under `--go`: A to D, then the BOARD STOP (recorded as its own line `E2`), then E. The board stop saves the matching live crontab lines with their md5 BEFORE it comments them out (see Step I below). E2 `ok` and `already_applied` let E run; E2 `not_checked` (no match, a save file that differs, a failed write) stops the run before E, exit 2, the Keeper switch untouched. E also does not run unless the saved Keeper cron file (step B) and, when E2 is `ok`, the saved board file exist with a matching md5, and its own saved copy of the inside file matches its md5 before the inside file is changed: otherwise E is `not_checked` with the reason and nothing is changed. A retry of E (inside file already `enabled:false`) reuses the first saved file that is not off; with none, E is `not_checked` `inside file already off and no saved original: nothing changed`; rollback refuses a saved file that is off (`saved inside file <path> is already off: nothing put back`).

Step E: Gate text: `docs/keeper-off-runbook.md` step E. In the tool (`--go`): saves `dume-keeper-inside.json` (file + md5, new names, never overwritten), writes it back with `enabled` false (atomic replace), reads `ps -eo args` for `keeper.py`, reads the mtime of `<state-dir>/keeper-state.json` twice, 60 seconds apart. ok needs enabled false, no `keeper.py` in ps, both mtimes equal.

## Step F: cutover --apply

needs Alan's go, not run by this runbook. Once only: `bifrost.cutover ... --apply` (with `--kv`). A refusal "already has events" is recorded `already_applied` and never retried; the record file makes that hold after a restart.

## Step G: ledger_verify.py, I18 and I21 retired

needs Alan's go, not run by this runbook. Tower code, not in this repo: how I18 and I21 are retired is a hand step. The tool needs the file `<state-dir>/ledger-verify-retired.txt` (made by hand after the retirement); without it step G is `not_checked`. It then runs `python3 ~/wo/ledger_verify.py`; exit not 0 is `not_checked` with the invariant ids found on lines that say fail. `run_verifier` is a guess (runs python3 ~/wo/ledger_verify.py, non-zero exit = failing); to be checked by a person.

After the verifier runs clean, step G also calls the Keeper-state retire (informational: it is written into the G record as `keeper state: ...` and never blocks H). With `--keeper-state PATH` (inside the state folder; without it the words are `no keeper state path given`): the file is copied to `<state-dir>/keeper-state-saved-<ts>.json` with `.md5` (never overwritten), then renamed to `<PATH>.retired-<ts>` (never deleted); a re-run finds it renamed and says `already renamed`. The three KV keys `_keeper_reads`, `_keeper_prs`, `_keeper_meta` are read (the live KV, read only) and each value saved to `<state-dir>/keeper-kv-<key>-<ts>.json` with `.md5`; they are NOT removed, so the part is always `not_checked` with the words `KV keys saved, not removed: a real KV delete waits for Alan's word at cutover`. `--rollback` renames the retired file back only if its md5 matches the saved copy.

## Step H: first checks

needs Alan's go, not run by this runbook: drift check (`tools/drift_daily.py --kv`, exit 0 = not_checked empty), one shadow_daily (`tools/shadow_daily.py --kv`), one test ticket moved one stage. The test ticket is moved with `python3 -m bifrost.back_move --db <db> --ts TS --ticket ID --to <stage> --apply` (cwd `engine/`, never run against anything real by the tests); the ledger stage is read before and after (`ledger.load_state`), ok needs after = before + 1. Args: `--test-ticket ID` (a hand-made TEST ticket; without it step H is `not_checked`: `no test ticket given`), `--test-to STAGE` (default: next stage), `--bodies FILE` (back_move bodies file, needed for a ticket at stage 0). A refusal, exit not 0 or no output is `not_checked`, never ok. Under `--kv` (always, with `--go`) the move is `python3 -m bifrost.back_move --kv --ticket ID --to <stage> --apply` (no `--db`, no `--ts`, no `--bodies`; back_move has its own `--kv` mode) and the stage before and after is read from the KV (`kv_ledger.engine_view` of the stored row); a stage that cannot be read as a number, a back_move exit not 0 or no output is `not_checked`, never ok.

## Step I: rollback

needs Alan's go, not run by this runbook. Stop the new board writer by hand first, then restore saved cron lines; this tool stops no writer, and every step I result holds the words `this tool stopped no writer` (board part when lines go back: `saved board lines put back; this tool stopped no writer`). `--rollback --go "<text>" --kv --ts TS`: ok ONLY when all three hold: (1) the saved board lines were put back (md5 matched) OR the go record says the board stop was `already_applied` (words: `no board line was paused by the go: nothing to put back`), (2) `dume-keeper-inside.json` was restored from the copy step E saved (md5 checked, written back, read back; words `keeper switch put back from <file> (md5 <md5>)`; no E copy in the record: `keeper switch: no saved copy of the inside file in the record: not checked`), (3) the Keeper cron line is back. Anything not restored keeps step I `not_checked`. A saved file whose md5 does not match: nothing is put back at all. Checks the saved file (step B) against its md5, then appends the saved cron lines the live crontab lacks (one restore: the Keeper lines and, if an EARLIER board stop saved `<state-dir>/board-cron-<ts>.txt` with its `.md5`, those board lines) (the live crontab is saved to a new file first; nothing is removed). Stopping the board writes (`--board-cron-pattern REGEX`, default `board_autofix\.py|board_cleanup\.py|ledger\.py publish`; board_poller and board_releases_refresh are not matched): reads the live crontab, saves the matching live lines to `<state-dir>/board-cron-<ts>.txt` with `.md5` beside it (never overwritten), writes the crontab back with them prefixed `#PAUSED-<DD-MM>-board `. Result: `ok` (lines paused); `already_applied` (every matching line is already commented out); `not_checked` (no line matches at all, commented or not, a save file that differs, a failed crontab write): in that case step I is recorded `not_checked` with that sentence, never ok. In `--rollback` the saved board lines go back through the same restore as the Keeper lines, only if their md5 still matches. The rollback NEVER calls the board stop and never pauses a line: it only puts back lines an earlier stop saved. With no saved board file the board part is `not_checked` (`board: no saved board file: nothing touched`), the crontab is not changed for the board, and the Keeper line is still put back; a saved board file whose md5 does not match: `saved board file <path> does not match its md5: nothing put back`, nothing is put back at all. Only `--go` calls the board stop (step E2); `--rollback` never calls it.

## Observe and check the record (owner-run)

`--observe` reads and records what is there on a tower where Keeper is already off. It is read only by construction (the env it gets has no writer; the crontab, the inside file, the ledger, the KV and the board are never written, the cutover and `--apply` are never called) and it writes exactly one new file: `<state-dir>/keeper-off-record-observed-<ts>.jsonl`, one `{"step","result"}` line per step A to I (`result` = `status`, `seen`, `command`, `time`, Dubai time). The file is opened only after the env is built and all nine steps are read, so a failure before that leaves no file (not even an empty one). What is recorded and printed is verbatim (the cron line, the keeper lines from `ps`) except env assignments: any `NAME=value` token whose NAME contains `token`, `key`, `secret` or `password` (any case) is recorded as `NAME=<redacted>`; a secret that is not written as such an assignment is NOT redacted, so the owner reads the file before keeping or sharing it. The file is created new; an existing one is refused: `keeper_off: REFUSED: <path> exists; nothing was run.`, exit 2. A step it cannot read is `not_checked`; a step it will not do is `not_run` with the reason (a status word that only an observed record holds; the real run never writes it); nothing is recorded `ok` that was not read. It never stops early: all nine lines are written. The tool is not run by the builder of this row: NOT CHECKED on the live tower (crontab, inside file, ps, mtimes, KV); the tower facts below are relayed from `docs/keeper-off-dry-run-01-12.md` and `docs/plan-v2.0.md` line 108, not re-run.

Preconditions:

1. A tower shell with a bifrost-2.0 checkout and `git fetch origin main` done (step A reads `git log origin/main --oneline` and does not fetch).
2. The tower python that opens the KV.
3. The state folder (`~/wo/state`) readable.
4. `--ts` is a number never used for an earlier observed record.
5. `--expect` is the row count the cutover used (NOT CHECKED: 792 or 47; supplied by the tower owner at install).
6. For a real `--go` only: the owner's go text relayed with a WO id, and the owner's decision that a real run is wanted, which it should not be while Keeper is already off.

Who types what: the tower operator types

```
python3 tools/keeper_off.py --observe --kv --ts TS --expect N --state-dir ~/wo/state
python3 tools/keeper_off.py --check-record ~/wo/state/keeper-off-record-observed-TS.jsonl
```

The owner reads the printed lines and the file and decides whether the record is enough; nobody types `--go` or `--rollback`. The file is the evidence kept for G11. `--observe` needs `--ts`, `--expect` and `--kv` (else `keeper_off: NOT CHECKED: --observe needs --ts N, --expect N and --kv; nothing was run.`); with `--go`, `--rollback`, `--run` or `--db` it is refused (`keeper_off: REFUSED: --observe is read only and does not take --go, --rollback, --run or --db; nothing was run.`), exit 2, nothing runs. Exit codes of `--observe`: 0 when every step is `ok` or `not_run`, 1 when any is `refused`, otherwise 2 when any is `not_checked`.

What each observed step means:

- A: the four blockers are on origin/main, same check as the real step A (`ok` or `refused`).
- B: every `keeper.py` line of `crontab -l` is commented out: `ok` with `paused: <n> keeper.py lines, all commented`; an uncommented one: `refused` naming it; no `keeper.py` line: `not_checked`. No file is saved.
- C: an uncommented `bifrost_feed.py` line in `crontab -l`: `ok` with the line; none: `not_checked` `no live bifrost_feed.py line`. The feed log is NOT read (its path is NOT CHECKED), and `seen` says `feed log not read`. The retired `run-feed.sh` lines are not looked for.
- D and F: `not_run`.
- E: `ok` only when `<state-dir>/dume-keeper-inside.json` reads as JSON with `enabled` false, `ps` shows no `keeper.py`, and the two mtimes of `keeper-state.json` (60 seconds apart) are equal; each fact is in `seen`. Anything else: `not_checked`. The file is never written.
- G: `ok` only when `<state-dir>/ledger-verify-retired.txt` exists and the verifier exits 0 with no failing id; a missing file or a failing id: `not_checked` naming it. The verifier is `python3 ~/wo/ledger_verify.py`, tower code that is not in this repo (NOT CHECKED whether it writes anything; the operator reads the file before the first observe run).
- H: `ok` when the drift check has `not_checked` empty; the `shadow_daily` exit is written into `seen` (informational); `test ticket not moved: a ledger write, only under --go`.
- I: `not_run`, `rollback is never observed`.

`--check-record PATH` reads a record file (last line of a step wins; a real-run record or an observed one) and prints `<step>: <status> | <seen>` per step A to I (`<step>: missing` for a step not in the file; `E2` lines are listed, not counted), then `keeper_off: record <file name>: accounted <n> of 9, open: <steps or none>`. Accounted = `ok`, or `not_run` with a reason. Open = `not_checked`, `refused`, `started`, `already_applied` or missing. Exit 0 only when open is `none`, else 2. A file that is missing, not a regular file (folder, FIFO), a symlink, over 8 MiB, not UTF-8, with `NaN`, nested deeper than 100, or with a `step` that is not a string gives one `keeper_off: NOT CHECKED: <reason>` line and exit 2.

What is not run, and why (Facts, read 03-12-2026):

- D and F: `done 29-11 by hand on the tower (docs/plan-v2.0.md W9-3, tower fact), the cutover is never run again by this mode`. The cutover `--apply` was done by hand on 29-11 01:36 and a second `--apply` is refused by design.
- The test ticket move of step H: a ledger write, only under `--go`.
- I: rollback would put Keeper back.
- A real `--go` run: it changes the crontab, the inside file and the ledger. A real `--go` run is the owner's separate decision and today ends E `not_checked`, F `already_applied` (exit 2), because Keeper was switched off by hand on 29-11 (`docs/plan-v2.0.md` line 108): step E finds the inside file already off with no saved original, and the cutover says "already has events".
