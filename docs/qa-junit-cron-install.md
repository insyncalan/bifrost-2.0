# QA junit producer: install and operate (row 2290)

`tools/junit_producer_cron.py` makes `FACTS/<ref>-<head8>/junit.xml` (FACTS = `~/bifrost2/qa-runs/facts`) for stage 2 heads, so `tools/build_results.py` finds a run folder. It calls `tools/qa_server/qa_run.sh` and `qa_junit.py`; it edits neither. The tower makes no gh call: the head comes through Dum-E and the mirror.

## What one tick does

1. Reads the stage 2 rows from the KV (the reader of build_results) and the ticket bodies from `--bodies FILE` (JSON `{ticket: body}`), in ticket-number order.
2. Skips a row whose `FACTS/<ref>-<head8>/junit.xml` exists. `<ref>` is the pr number, or `row-<N>` for a branch-only row. Takes the first other row: ONE run per tick, the others wait. A row whose branch is not `row-<N>`, whose head is not 40 hex or whose pr is not a number prints `REFUSED: ...` and does not use the tick. A row with no head prints `NOT CHECKED`.
3. Writes `RUNS/named/<ref>.txt` from the `DoD-` lines of the body (the list build_results reads), one test per line, each once.
4. A PR row: `dume git fetch pull/<N>/head --sha <head>` (at most 120 seconds). A failed or late fetch, or a head the mirror still lacks, prints `NOT CHECKED: head not in the mirror` and nothing runs. The mirror is `$DUME_MIRROR` or `~/wo/mirror`, repo `insyncalan__bifrost-2.0.git`; `--mirror DIR` overrides it. The base is the mirror's `refs/mirror/heads/main`; none = `NOT CHECKED`.
5. Shallow clone (depth 1) of the head and the base from the mirror to `RUNS/work/<ref>-<head8>`.
6. `bash loadgate.sh -p 70 -w 300 -- timeout -k 10 900 bash qa_run.sh --repo DIR --head SHA --base SHA`, with an environment of PATH and HOME only (`QA_RUNS` is added only when `--runs` is not the default folder). Load over the gate: `NOT STARTED` line, next tick tries again.
7. Removes the clone, also after a failed or timed-out run. A run with no `junit.xml`, or a timeout, removes any half file and prints `NOT CHECKED: ticket N: <reason>`.

Exit 0: a junit.xml exists, nothing to run, or NOT STARTED; a refused or no-head row is printed and skipped. Exit 2: a run failed or timed out, the head is not in the mirror, or a row is unreadable and no other row is left to run.

## Dry first

Without `--apply` the tool reads the rows, picks the row and prints `dry: would fetch ... ; nothing run`. It fetches, writes and runs nothing.

    python3 tools/junit_producer_cron.py --bodies BODIES.json

## Install (by hand; the tool installs nothing)

    python3 tools/junit_producer_cron.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT --bodies BODIES.json [--logs-dir LOGS] [--runs DIR] [--mirror DIR]

It prints a `mkdir -p LOGS` comment (run it once) and one crontab line:

    17,47 * * * * flock -n STATE/junit-producer-cron.lock timeout -k 10 2400 PYTHON CHECKOUT/tools/junit_producer_cron.py --bodies BODIES.json >> LOGS/junit-producer-cron.out 2>&1

The printed line carries no `--apply`; going live is typing `--apply` into the crontab line by hand. Needs: `dume` on the cron user's PATH and allowed for `git.fetch`; `~/bifrost2/qa-runs` writable; something that keeps BODIES.json current (another row; not checked here).

NOT CHECKED: the allow rule for `git.fetch` on the bifrost repo, the exact `dume git fetch` repo option for bifrost, the cron identity, the real load at :17.

Row 2306: the producer runs `qa_run.sh --repo ... --ref <pr>` (or `--ref row-<t>` for a branch-only row), so the output is `FACTS/<ref>-<head8>/junit.xml`, the folder `tools/build_results.py` reads; without `--ref` qa_run.sh still writes `local-<head8>`.
