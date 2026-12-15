# exit_facts: the producer of the exit_tick facts file (row 1987)

`tools/exit_facts.py` builds the file that `tools/exit_tick.py --facts` reads. Before this row the file was hand-made input (the LIMIT of rows 1968 and 1984). It decides nothing: the checks stay `exit_check`'s.

    python3 tools/exit_facts.py --gh-facts DIR --bodies FILE --runlog FEED_RUN_LOG --kv --out FILE [--mirror DIR] [--write]

## Sources

- `--gh-facts DIR`: the files `<ticket>-<head8>.json` written by `tools/gh_facts_collect.py` (row 1881, `--repo insyncalan/bifrost-2.0`). The newest `read_at` of a ticket wins.
- `--runlog` and `--kv`: the READY_FOR_QA signal of each ticket at stage 2, read the way `exit_tick.py --kv --runlog` reads it. `--db` is retired (row 2336): REFUSED, exit 2.
- `--state-bodies` (row 2208): `--bodies` is the writer's `exit-bodies.json` from `tools/exit_facts_run.py`, `{"version": 2, "written": epoch seconds, "bodies": {ticket: body}}`; a file with no marker, an old unwrapped file, a hostile marker or older than 180 minutes (`BODIES_MAX_AGE`) is NOT CHECKED, rc 2, nothing is made from it. `exit_facts_run` passes it when it builds or reads its own file; a hand-made `--bodies` file without the flag is read as before.
- `--bodies FILE`: `{ticket: ticket body text}`. The `DoD-` lines of the body name the tests (`tests/<file>.py::<name>`).
- `--mirror DIR`: the tower mirror folder (default `$DUME_MIRROR` or `~/wo/mirror`). The tests the PR adds or changes are read from git in it (`exit_check.tests_changed`, against `refs/mirror/heads/main`); the tool fetches nothing.

## What it writes

One entry per ticket, `{ticket: {ticket, head, ready_for_qa, named_tests, tests_in_change, tests_changed, pre_ci, scan}}`. `pre_ci` is the repo's tests run on that head (pass or fail), `scan` is the Scan run (clean or fail). A check that was not read, facts of another head, PR, ticket or repo than the signal, a ticket with no `DoD-` line, a diff that could not be read: the ticket is left out and listed as `NOT CHECKED: <ticket>: <why>`. A failed check is written as `fail` (exit_tick then makes a fail event and a builder job); it is never turned into a pass.

dry is the default: it prints and writes nothing. `--write` writes the whole file at once (temp file, then rename), so an entry of an earlier run does not stay. The file is written with mode 0600. A bad argument, and `--help`, returns 2. A dry run still does read-only git in the mirror (it has to, to know the tests the head changed); it writes nothing. A ticket naming more than 200 tests, an id over 300 characters, or a `DoD-` line with no `|` is NOT CHECKED. Output: one summary line `exit_facts tickets=<n> entries=<n> not_checked=<n> written=<path or ->`; exit 0 = all written, 2 = anything NOT CHECKED.

## Run it

    python3 tools/exit_facts.py --gh-facts STATE/gh-facts --bodies STATE/bodies.json --runlog STATE/feed-runs.jsonl --kv --out STATE/exit-facts.json --write
    python3 tools/exit_tick.py --kv --runlog STATE/feed-runs.jsonl --facts STATE/exit-facts.json --done STATE/exit-done.json

(`exit_tick.py --facts` is the second line; add `--apply` only as `docs/exit-tick-install.md` says.)

## Limits

- not run against the live Dum-E, the live mirror, the live ledger or the tower crontab: NOT CHECKED.
- the bodies file is input; what writes it is not part of this row. A hand-made bodies file or a hand-made facts file can still say what it likes; this tool removes the hand-made file as the only source, it does not make forging impossible.
- the bifrost-2.0 layout of the dume reads is as assumed in row 1881.
