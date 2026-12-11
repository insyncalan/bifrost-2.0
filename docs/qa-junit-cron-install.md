# QA junit producer: install and operate (row 2290)

`tools/junit_producer_cron.py` makes `FACTS/<ref>-<head8>/junit.xml` (FACTS = `~/bifrost2/qa-runs/facts`) for stage 2 heads, so `tools/build_results.py` finds a run folder. It calls `tools/qa_server/qa_run.sh` and `qa_junit.py`; it edits neither. The tower makes no gh call: the head comes through Dum-E and the mirror.

## What one tick does

1. Reads the stage 2 rows from the KV (the reader of build_results) and the body of the picked ticket in ticket-number order. Body source (row 2308): without `--bodies` the body comes from the Dum-E store (the reader of `tools/pickup_inputs.py`, `Live.doc`; it needs `~/wo` or `$BIFROST_WO` in the producer's environment). `--bodies FILE` is optional: a plain JSON `{ticket: body}` map, or a v2 file `{"version": 2, "bodies": {...}}` (unwrapped). A body that cannot be read (no store copy, not text, blank, wrong file shape) prints `NOT CHECKED: ticket N: no named tests (...)`, exit 2, nothing runs.
2. Skips a row whose `FACTS/<ref>-<head8>/junit.xml` exists. `<ref>` is the pr number, or `row-<N>` for a branch-only row. Takes the first other row: ONE run per tick, the others wait. A row whose branch is not `row-<N>`, whose head is not 40 hex or whose pr is not a number prints `REFUSED: ...` and does not use the tick. A row with no head prints `NOT CHECKED`.
3. Writes `RUNS/named/<ref>.txt` from the `DoD-` lines of the body (the list build_results reads), one test per line, each once.
4. A PR row: `dume git fetch pull/<N>/head --sha <head>` (at most 120 seconds). A failed or late fetch, or a head the mirror still lacks, prints `NOT CHECKED: head not in the mirror` and nothing runs. The mirror is `$DUME_MIRROR` or `~/wo/mirror`, repo of the row: `insyncalan__bifrost-2.0.git` when `gh_state.repo` is `insyncalan/bifrost-2.0`, `insyncalan__clark.git` for `insyncalan/clark` (the fetch then carries `--repo code`; a bifrost fetch is unchanged, Dum-E takes no bifrost repo); a row with no `gh_state.repo` takes `--default-repo` (the cron line passes `insyncalan/clark`, because the writer drops the key for a clark row; the option itself defaults to bifrost); any other repo prints `NOT CHECKED: ticket N: the row's repo is not one of ...` and the row is skipped; `--mirror DIR` overrides it. The base is the mirror's `refs/mirror/heads/main`; none = `NOT CHECKED`.
5. Shallow clone (depth 1) of the head and the base from the mirror to `RUNS/work/<ref>-<head8>`.
6. `bash loadgate.sh -p 70 -w 300 -- timeout -k 10 900 bash qa_run.sh --repo DIR --head SHA --base SHA`, with an environment of PATH and HOME only (`QA_RUNS` is added only when `--runs` is not the default folder). Load over the gate: `NOT STARTED` line, next tick tries again.
7. Removes the clone, also after a failed or timed-out run. A run with no `junit.xml`, or a timeout, removes any half file and prints `NOT CHECKED: ticket N: <reason>`.

A row whose `qa_run.sh` answers `NOT_CHECKED no changed tests` (exit 2: a PR head already in main, like a merged PR) prints `NOT CHECKED: ticket N: no changed tests ... skipped`, writes no junit.xml, and the next row is taken in the same tick (any other failure still stops the tick at that row). Exit 0: a junit.xml exists, nothing to run, or NOT STARTED; a refused or no-head row is printed and skipped. Exit 2: a run failed or timed out, the head is not in the mirror, or a row is unreadable and no other row is left to run.

## Dry first

Without `--apply` the tool reads the rows, picks the row and prints `dry: would fetch ... ; nothing run`. It fetches, writes and runs nothing.

    python3 tools/junit_producer_cron.py

## Install (by hand; the tool installs nothing)

    python3 tools/junit_producer_cron.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT [--bodies BODIES.json] [--logs-dir LOGS] [--runs DIR] [--mirror DIR]

It prints a `mkdir -p LOGS` comment (run it once) and one crontab line:

    17,47 * * * * flock -n STATE/junit-producer-cron.lock timeout -k 10 2400 PYTHON CHECKOUT/tools/junit_producer_cron.py --default-repo insyncalan/clark >> LOGS/junit-producer-cron.out 2>&1

Row 2323: a run that ends NOT CHECKED (no `junit.xml`, a timeout, a failed shallow clone) writes `FACTS/<ref>-<head8>/qa-failed`, one line `<UTC time> exit <code>`. The next ticks skip that row for 6 hours (`RETRY_AFTER` in `tools/junit_producer_cron.py`) with `NOT CHECKED: ticket N: qa_run failed at <time>, retry after <time>` and take the next row. A new head has a new folder and is tried at once; a `junit.xml` ends the row. The load gate (exit 75) and the dry path write no marker. A person may delete the marker file to retry sooner.

The printed line carries no `--apply`; going live is typing `--apply` into the crontab line by hand. Needs: `dume` on the cron user's PATH and allowed for `git.fetch`; `~/bifrost2/qa-runs` writable; the Dum-E store (`~/wo`) readable by the cron user (not checked here). The cron stays DRY until row 2308 is merged and Jarvis installs it.

NOT CHECKED: the allow rule for `git.fetch` on the bifrost repo, the exact `dume git fetch` repo option for bifrost, the cron identity, the real load at :17.

Row 2306: the producer runs `qa_run.sh --repo ... --ref <pr>` (or `--ref row-<t>` for a branch-only row), so the output is `FACTS/<ref>-<head8>/junit.xml`, the folder `tools/build_results.py` reads; without `--ref` qa_run.sh still writes `local-<head8>`.
