# qa_facts_make: the producer of the qa_tick facts file (row 1991)

`tools/qa_facts_make.py` builds the file that `tools/qa_tick.py --kv --facts FILE` reads. Before this row the file was a hand file. It decides nothing: the checks stay `qa_results`' and `qa_glue`'s. Second of N7a to N7e.

    python3 tools/qa_facts_make.py --bodies FILE --repo DIR [--runs DIR] --out FILE [--write] [--base-file FILE]
    python3 tools/qa_facts_make.py --bodies FILE --repo DIR --out FILE --write --run --live-file FILE [--max-runs N] [--timeout SECONDS]

## Inputs

- `--bodies FILE`: `{ticket: ticket body text}`; the `DoD-` lines name the tests. A file that is a FIFO, a link, a folder, over 8 MiB, not UTF-8, `NaN`, too deeply nested or not an object is NOT CHECKED (exit 2).
- `--repo DIR`: a checkout of the repo with `origin/main` fetched. It is read for `git merge-base origin/main <head>` and for the tests the head changed. A head that is not fetched there is NOT CHECKED for that ticket.
- `--runs DIR`: the QA Server run folders `<pr>-<head8>/` written by `tools/qa_server/qa_run.sh` (`verdict.txt`, `test_honesty.json`, `ci_runs.json`). Default `/home/creaite/bifrost2/qa-runs/facts`.
- `--base-file FILE`: optional `{ticket: base sha}`; without it the base is the merge-base above.
- The tickets and their PR number and head come from the KV, read only (`kv_ledger.cli_open`): every ticket at engine stage 3 with a PR and a full head.

## What it writes

Per ticket `{start, named, order, apply}`. `order` and `apply` hold the lines `test_honesty`, `ci` and `server` made from the run folder (run_id and finished_at from the mtime of `verdict.txt`). The `server` line follows the first word of `verdict.txt`: `QA_FAILED` with any cause words is a failing line (the cause words travel as `evidence`), `NOT_CHECKED` is a not-checked line and also makes `test_honesty` not checked, `PASS` is a pass; any other word is NOT CHECKED, no entry. A failed or not-checked run therefore never reaches QA_PASSED. `reads` is made by `qa_tick --gh-facts` (qa_feed). Two traps are handled: the ref in `verdict.txt` is the PR number, not the row number; `ci_runs.json` has no `head_sha`, so the head of the folder is added. A folder that is missing, unreadable, or for another PR or head is NOT CHECKED: no entry, never a pass.

scope: there is no producer in this repo (N17 is the scope producer). No `scope` line is made, so a ticket can come out QA_FAILED but QA_PASSED stays owed until that producer exists.

Dry is the default: it prints the facts and `would write <n> tickets`, writes nothing, starts nothing. `--write` writes the whole file at once (temp file, fsync, rename), mode 0600, so an entry of an earlier run does not stay. An `--out` that is a FIFO, a link or a folder, or whose folder does not exist, is REFUSED (exit 2). Exit 0 all made, 2 anything NOT CHECKED or REFUSED.

## The switch and --max-runs

`--run` starts `bash <repo>/tools/qa_server/qa_run.sh <pr>` for each ticket that has no valid run folder for its head. It needs `--live-file FILE`, a regular file a person made: without it the tool prints `REFUSED: --run needs --live-file FILE and that file must exist`, exits 2 and starts nothing. The rule is that the switch stays off until a person creates it; this tool never creates it. At most `--max-runs N` runs per pass (default 1), under a non-blocking lock `<out>.lock`. A runner exit other than 0, 1 or 2, or a timeout, is NOT CHECKED for that ticket. `--timeout` default 1800 seconds is a guess, NOT CHECKED against a real run. Two runs of one PR must not overlap (`qa_run.sh` removes its own `pr-<N>` clone folder first); the lock covers only this tool, not a hand run.

## What the QA Server owner provides

- the box that runs this tool (the tower or the QA Server: NOT CHECKED, the owner says at install);
- a `gh` login on that box (`qa_run.sh` clones the PR head and reads the Actions jobs);
- the load gate (`tools/qa_server/loadgate.sh`, `-p 70`) used by `qa_run.sh`;
- a checkout of the repo with `origin/main` fetched, given as `--repo`;
- the real `$FACTS` folder path (NOT CHECKED here; the default is the one above).

A run folder of a local run (ref `local`) is not read: NOT CHECKED whether the box also uses that form.

## Install

    python3 tools/qa_facts_make.py --bodies STATE/bodies.json --repo CHECKOUT --out STATE/qa-facts.json            # dry, look first
    python3 tools/qa_facts_make.py --bodies STATE/bodies.json --repo CHECKOUT --out STATE/qa-facts.json --write
    python3 tools/qa_tick.py --kv --facts STATE/qa-facts.json                                                      # dry plan
