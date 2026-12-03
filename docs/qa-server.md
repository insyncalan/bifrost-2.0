# QA Server: run QA on one PR (W5-5)

QA checks run on the QA Server with ONE command. The script is `tools/qa_server/qa_run.sh`. Server details: not measured here (this page says what the script needs and does, from the script itself; the box is not described).

## What the server needs

- `git`, `python3`, `node` and `npm` (the script runs `npm ci --ignore-scripts` in `engine/xstate` when a lockfile is there and `node_modules` is not).
- `gh`, logged in with read access to Actions (PR runs clone with `gh repo clone`, check out with `gh pr checkout` and read the Actions jobs of the head).
- `nproc` (the load gate `tools/qa_server/loadgate.sh -p 70` uses it for the core count).
- The directory `/home/creaite/bifrost2/qa-runs` (default of `QA_RUNS`; the script creates it).

## The one command

    bash tools/qa_server/qa_run.sh <pr-number>

A fresh clone of the PR head, the QA checks, one verdict line. On a clone you already have (fixtures, no network):

    bash tools/qa_server/qa_run.sh --repo DIR --head SHA --base SHA

Settings (environment): `BIFROST_REPO` (default `insyncalan/bifrost-2.0`), `QA_RUNS`, `FACTS` (default `$QA_RUNS/facts`), `HONESTY` (path of honesty_check.py instead of the copy taken from the base), `QA_LOADGATE`, `QA_NAMED`, `PRE_CI_FROM`.

## Output and exit codes

The last line, also written to `verdict.txt`:

    QA <ref> <head8> PASS|QA_FAILED|NOT_CHECKED <what>

`<ref>` is the PR number, or `local` for the `--repo` form.

| Exit | Word | `<what>` |
|---|---|---|
| 0 | PASS | a free-text summary (honesty ok, tests run, pre-CI and CI state, and what was NOT RUN) |
| 1 | QA_FAILED | the failing checks: `test_honesty`, `tests:<module>`, `pre_ci:<steps>`, `ci` |
| 2 | NOT_CHECKED | the checks that could not run: `test_honesty`, `tests:<module>` (load gate did not start it), `npm_ci`, `pre_ci`, `ci`; also a bad argument (usage) or a bad sha |

A failure wins over a not-checked: any failing check gives QA_FAILED. A check that did not run is never a pass.

## Where the run files go

`$FACTS/<ref>-<head8>/` (default `/home/creaite/bifrost2/qa-runs/facts/<ref>-<head8>/`): `verdict.txt`, `test_honesty.json` and `.err`, one `<module>.log` per changed test module, `npm.log`, `pre_ci_facts.json`, `pre_ci.out` and `.err`, `base-tree/` (a worktree of the base), and for PR runs `ci_runs.json` and `ci.txt`. PR clones are in `$QA_RUNS/pr-<pr>/`. `engine/bifrost/qa_glue.py` reads `verdict.txt` and `test_honesty.json` of one run folder to build the engine's QA event. `junit.xml` (the named tests of `$QA_NAMED`, with head and ref in the root element, written by `tools/qa_server/qa_junit.py` only when complete, never changes the verdict or the exit code) and `junit.log`; env `QA_JUNIT_TOOL` (the helper) and `QA_JUNIT_TIMEOUT` (default 900 seconds); no named file or no `timeout` command = the step is skipped; no `junit.xml` = the reader says NOT CHECKED.

## What it checks

- test honesty: `tools/honesty_check.py` taken from the BASE (a PR cannot edit its own checker).
- the changed `engine/tests/test_*.py` modules, one at a time, through the load gate at 70 percent.
- pre-CI: `tools/pre_ci.py` of the base, when the base has one (else "pre-CI NOT RUN"). Its named-tests step reads `$QA_NAMED`, default `$QA_RUNS/named/<ref>.txt`, one `tests/<file>.py::<name>` per line; with no such file the step is not checked.
- CI (PR runs only): the Actions jobs of the newest run on this head. Mac and mergify jobs are ignored and skipped jobs count for nothing.

## What it does NOT run

Scope (needs a ticket spec), the read and by-eye: a PASS line says `scope/read/by-eye NOT RUN here`. The Mac shards are not coordinated here. For the `--repo` form CI is not read: the line says `CI not run (local)`.
