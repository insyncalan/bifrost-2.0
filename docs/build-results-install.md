# Build results: install and operate

`tools/build_results.py` makes `STATE/build-results.json`, the file `tools/build_progress_tick.py --results` reads. It is read only: it never runs a test or any code of a PR. It reads the tickets at stage 2 from the KV (tower python), the stage clock events, the ticket bodies and the `junit.xml` of each ticket's QA run folder. Dry is the default; `--write` is typed by a person, never put in the cron line. Row 2351: `--refresh-bodies` (off by default, typed by Jarvis in the cron line) first reads the stored body of each stage-2 row and merges it into the `--bodies` file, whole, only with `--write` (without it one `would write:` line and nothing is written); a body that cannot be read keeps its old entry and is NOT CHECKED (exit 2).

## What one run does

For each ticket at stage 2 it makes one entry, or leaves the ticket out with `NOT CHECKED`:

1. `hour` and `since` come from the latest stage 2 clock event (`engine/rules/sweep.json` clocks "2": `BUILD_ENTRY_CHECKED`, `QA_FAILED`) in `sweep-events.json`.
2. `named` is the list of ids of the `DoD-` lines of the ticket body in `bodies.json` (`exit_facts._named`).
3. `results` is `pass`, `fail` or `missing` for each named test, read from `RUNS/<pr>-<head8>/junit.xml`. The root `<testsuites>` must carry the ticket's head and PR (`head`, `ref`), else the ticket is left out.
4. `history` is the counts logged at earlier hours of the same window; a new `since` (a QA fail or a new entry) starts a new window.

It prints one `NOT CHECKED: ticket <t>: <why>` line per ticket left out, then:

    build_results tickets=<n> entries=<n> not_checked=<n> written=<path or ->

A row with a `row-<N>` branch and no PR (pr null, no head on the row) has no PR number to name a run folder. Its head comes only from an injected `head_reader(ticket, row)` (`main(head_reader=...)`); the KV row is never the source. Its junit is read from `RUNS/row-<N>-<head8>/junit.xml` (root `ref` = `row-<N>`). If the row carries a `branch` field it must be `row-<N>`, else NOT CHECKED; a row with no `branch` field is read through the reader alone. When that folder is absent, no test has run on that head: the row is NOT CHECKED "no run started on that head" with no entry (never count 0), as for a PR row (PM ruling 10:40). A folder that exists without `junit.xml` (run started or crashed) is NOT CHECKED, never 0. `main()` has no reader by default (a branch-only row is then NOT CHECKED "branch head not read: no head reader wired"); the cron entry (the `__main__` block, row 2288) wires the live one: `tools/head_source.live_reader` over the Dum-E `commit.get` READ op through `bifrost.head_source` (no gh call). An unreadable head is NOT CHECKED "branch head not read: <why>", never the bare words "no pr or head on the row" (that line stays for a PR row with no pr or head). A PR row whose run folder is absent is NOT CHECKED "no run started on that head". The producer of the run folders is its own row (Jarvis ruling 10:40), not part of this tool.

`--write` makes the `--runs` folder when it is absent (`os.makedirs`, mode 0700).

A PR row with no `junit.xml` yet, an unreadable or hostile file, or a file of another head is `NOT CHECKED`, never `missing` and never a pass. A run that makes 0 entries never replaces a good `build-results.json`.

## The state folder

| File | What | Made by |
| --- | --- | --- |
| `STATE/sweep-events.json` | `[{"ticket", "event", "ts"}]`, the clock events | another row (not checked here) |
| `STATE/bodies.json` | `{ticket: body text}`, the same input as `tools/exit_facts.py --bodies` | another row (not checked here) |
| `STATE/build-history.json` | `{ticket: {"since": int, "by_hour": {"<h>": count}}}` | this tool, with `--write` |
| `STATE/build-results.json` | the entries below | this tool, with `--write` |
| `STATE/build-results.cron.lock`, `LOGS/build-results.out` | the lock and the log of the cron line | cron |
| `RUNS/<pr>-<head8>/junit.xml` | junit of the named tests, in the QA run folder | `tools/qa_server/qa_run.sh` (row N3c) |

`RUNS` is `--runs` (default `/home/creaite/bifrost2/qa-runs/facts`). Whether this tool runs on the QA Server or reads that folder over a mount from the tower is the installer's choice; both work, the tool only reads the path.

## The entry

    {"<ticket>": {"named": ["tests/<file>.py::<name>", ...], "results": {"<test>": "pass"|"fail"|"missing"}, "hour": <int>, "since": <int>, "history": [<int>, ...]}}

`build_progress_tick.py` reads `named`, `results`, `hour` and `history`; `since` is for people. The current hour's count is never in `history`.

## Install (by hand; the tool installs nothing)

Run `mkdir -p LOGS` once by hand, then print the line with `python3 tools/build_results.py --print-cron --state-dir STATE [--python P] [--checkout D] [--logs-dir D] [--runs D]` and put it in the crontab (minute 2 so it runs after the caller line and its file is at most 5 minutes old):

    2-57/5 * * * * flock -n STATE/build-results.cron.lock timeout -k 10 120 PYTHON CHECKOUT/tools/build_results.py --events STATE/sweep-events.json --bodies STATE/bodies.json --runs RUNS --history STATE/build-history.json --out STATE/build-results.json >> LOGS/build-results.out 2>&1

The printed line does not carry `--write`; a person adds it when the first dry run reads right. The job is watched by the heartbeat key `build_results` (every 5 minutes).

An entry of a branch-only row (no PR) also carries `"branch": "row-<ticket>"` (build_progress_tick --apply of #1002 reads it to bundle the branch); an entry of a row with a PR has no `branch` field. The readers (`build_progress_of`, `build_results_of`) ignore it.

## Exit codes

0 = every entry made (or no ticket at stage 2). 2 = anything `NOT CHECKED`, a bad argument, an unreadable events, bodies, history or KV, or `REFUSED: <path> exists and is not a regular file` (an `--out` or `--history` that is a folder, FIFO or symlink, dry or not). Never a traceback: a crash is `NOT CHECKED: build_results crashed (<Class>), nothing more done`.

## NOT CHECKED

Not run against the live KV, GitHub, Dum-E or the tower crontab. Not checked here: who makes `sweep-events.json` and `bodies.json`, whether the tool runs on the QA Server or over a mount, and a real `junit.xml` of a live run (the shapes `test_x.Class`, `engine.tests.test_x.Class` and `tests.test_x` are pinned on fixtures; the first is what `qa_junit.py` writes).

## Live head source (row 2128 part 2)

A stage 2 row with a `row-<ticket>` branch and no PR has its head read through the head source of row 2143 (`tools/head_source.py`, Dum-E `commit.get` only, no write): the command line and the cron entry always wire it (row 2288). `--repo` (default `insyncalan/bifrost-2.0`) names the repo that is read and, when given, replaces the default one. `--head-source` is the flag of row 2128 part 2 for the same wiring when `main()` is called as a function with no reader (there such a row stays NOT CHECKED without it). `--print-cron ... --head-source` prints the same cron line with `--head-source` added; a person puts it in the crontab. A head that cannot be read (no `~/wo/dume_cli.py`, no branch, no Dum-E answer) is NOT CHECKED for that row only. The requester `head_source` needs the Dum-E allow rule for `commit.get`.

Dry sweep log for the stage 2 rows (live KV and Dum-E, run by the tower owner; writes only into a scratch folder):

    sh tools/dry_sweep_log.sh SCRATCH_DIR STATE_DIR

It runs `build_results.py --head-source --write` into SCRATCH_DIR (never the STATE_DIR files), then `build_progress_tick.py --results SCRATCH_DIR/build-results.json` dry, and keeps both outputs in `SCRATCH_DIR/dry-sweep.log`. The log is evidence only when it was made on the tower with the live KV and Dum-E.
