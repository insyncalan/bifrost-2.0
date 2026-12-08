# qa_scope: the producer of the `scope` check line (row N17)

`tools/qa_scope.py` makes the `scope` line of the QA chain. Until this row no tool produced one, so QA_PASSED could never come out. It reads the facts file of `tools/qa_facts_make.py` (row N7b), the ticket body (`## Scope in and out`, the `In:` line, the DoD test ids) and the git diff of the head (`git diff --numstat -z --no-renames <base>...<head>` in `start.repo`), and adds ONE `scope` line per ticket to the `order` and `apply` lines of the facts.

## Run it

It is run by the same wrapper pass as qa_facts_make, after qa_facts_make and before qa_tick. Order: N7b (qa_facts_make) then N17 (qa_scope), because N7b rewrites the whole facts file on every run and a scope line put in by an earlier run is gone after it.

    python3 tools/qa_scope.py --facts FILE            # dry: prints, writes nothing
    python3 tools/qa_scope.py --facts FILE --write    # rewrites FILE with the scope lines

Input: `--facts FILE`, the file N7b wrote. `--write` is the only switch of this tool. Output: `would add scope to <n> tickets` (or `added scope to <n> tickets in <path>`), one line per ticket, then `qa_scope tickets=<n> scoped=<n> not_checked=<n> written=<path or ->`. Exit 0 = all done, 1 = a REFUSED (the file is a link, FIFO, folder, device or over 16 MiB), 2 = anything NOT CHECKED.

## What it decides

- every changed file named in the body (or a DoD test file, or under a named directory like `docs/row-texts/`) and none guarded: `scope pass`, extra files none.
- a changed file outside them is `extra`: the line is still a pass but carries `extra_files`, so the read becomes required (qa_results, qa_feed).
- a guarded path is ALWAYS extra, even when the body names it. The GUARDED list (one constant in the tool): `.github/`, `CODEOWNERS` (also `*/CODEOWNERS`), `tools/qa_server/`, `engine/bifrost/qa`, and the QA tools `tools/qa_scope.py`, `tools/qa_tick.py`, `tools/qa_facts_make.py`, `tools/qa_submit.py`, `tools/qa_tick_run.py`, `tools/qa_facts_run.py`, `tools/exit_tick.py` and the glob `tools/exit_tick*.py` (the QA's own code).
- it never writes a fail (a fail needs a rule the body cannot give; a later row).
- NOT CHECKED for a ticket (no scope line, an old one is dropped and said): no body, no head, no repo, base that differs from `git merge-base origin/main <head>`, a git failure or timeout, an empty diff, no In paths, not exactly one Scope section and one `In:` line, too large (diff over 2000 paths, path over 300 characters or with a newline, body over 1 MiB, over 200 In paths, git output over 8 MiB or 120 s).

## No new tick

No new tick and no new heartbeat key: the tool is not in `heartbeat.JOBS`, calls no `heartbeat.run` and has no cron line of its own. `qa_tick --apply` stays off until a person turns it on; this tool never turns it or any live switch on.

## Limits

- not run against a live facts file or the live checkout of the box: NOT CHECKED. `start.repo` must be a checkout that has the head and `origin/main`; the tower mirror is not used.
- the In text is written by the ticket author; any extra file requires the read, which is the brake.
