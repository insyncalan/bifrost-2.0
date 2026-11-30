# keeper_off run sheet: steps A to D with `tools/keeper_off.py --run` (row 1825)

Run sheet for the tool. The steps and their gates are in `docs/keeper-off-runbook.md`; this file only says what to type and what the tool prints.
Every line below was read in `tools/keeper_off.py`, `tools/keeper_off_env.py`, `tools/make_rows.py` and `engine/bifrost/cutover.py` on origin/main (head e3210d9).
NOT CHECKED = not run here: the live tower crontab, the live ledger, the live NATS bucket, a real `--run` on the tower.

## What runs and what does not

- `--run` runs steps A to D with the real adapters. Steps A, C, D only read. Step B writes one file and its md5 file under the state folder, never over an existing one.
- Steps E to I (Keeper off, `--apply`, verifier, first checks, rollback) are needs Alan's go, not run by this runbook. The tool has no real adapter for them (`--go` and `--rollback` print a NOT CHECKED line and exit 2).
- The record of the run is kept in memory only (`RealEnv.load_record` / `save_record`). A second `--run` starts again at step A: nothing is resumed from disk. Step B is safe to repeat with the same `--ts`: it finds its saved file, checks the md5 and says "already saved".
- Times in the output are Dubai time (UTC+4), format `DD-MM HH:MM Dubai`.

## Before you start (hand steps, outside the tool)

Run from the repo root of a bifrost-2.0 checkout on the tower. `--engine-dir` defaults to `engine` and is the cwd of the cutover, so `--rows` and a sqlite `--db` are paths relative to `engine/`.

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
 I. ROLLBACK: put the saved Keeper cron line back, stop the engine board writes, cutover events stay in the ledger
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

Without `--kv` step D uses the sqlite ledger (`--db`, default `ledger.sqlite`, relative to `engine/`). To check the live KV ledger instead (dry, `bifrost.cutover --kv`), add `--kv` and leave `--db` out (`--kv` with `--db` prints `REFUSED: --kv reads the live KV; --db is not used with it` and exits 2):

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

Cutover dry run, never `--apply`. The tool runs `python3 -m bifrost.cutover <rows> --ts TS --expect N --db ledger.sqlite` in `engine/` (with `--kv` instead of `--db`: `... --kv`).

- ok line: `D: ok | exit 0, count N = expect N | python3 -m bifrost.cutover rows.json --ts TS --expect N --db ledger.sqlite | <time>`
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
keeper_off: NOT CHECKED: the real adapters for --go and --rollback (steps E to I) are Alan's go and are not built; nothing was run.
```

The first is printed for `--run` without `--expect` or `--ts`; the second for `--go` or `--rollback`, and for `--expect` or `--ts` given without `--run`.

## Step E: Keeper off

needs Alan's go, not run by this runbook. Gate text: `docs/keeper-off-runbook.md` step E. In the tool: `--go "<text of Alan's word>"` exits 2, NOT CHECKED, nothing run.

## Step F: cutover --apply

needs Alan's go, not run by this runbook. Once only; a second apply is refused by the cutover (exit 2, "already has events"). `--go` exits 2, nothing run.

## Step G: ledger_verify.py, I18 and I21 retired

needs Alan's go, not run by this runbook. Tower code, not in this repo. `--go` exits 2, nothing run.

## Step H: first checks

needs Alan's go, not run by this runbook: drift check, one shadow_daily, one test ticket moved one stage. `--go` exits 2, nothing run.

## Step I: rollback

needs Alan's go, not run by this runbook. Rollback is not implemented in the real adapters: `--rollback` exits 2 with the NOT CHECKED line above and runs nothing. The hand rollback is in `docs/keeper-off-runbook.md` step I: put the saved cron line (the step B file) back, stop the engine board writes, cutover events stay in the ledger.
