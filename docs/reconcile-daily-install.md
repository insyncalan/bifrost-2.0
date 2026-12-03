# The daily ledger-vs-GitHub reconcile (row 2047)

`tools/reconcile_daily.py` compares every KV row with GitHub and the board once a day and tells Jarvis. It is READ ONLY: it never writes the KV, the board, GitHub or NATS. Its one write is the report file, and only with `--write --report FILE`.

## What it lists

Each mismatch is one line `MISMATCH row <t> <field>: ledger <x> github <y>` and one entry `{row, field, ledger, github}` in the report:

- `stage`: a row at Merged or Released whose issue is open; a row below Merged whose PR is merged or whose issue is closed.
- `pr`: the row's `pr` is not the linked PR.
- `owner`: both sides name an owner and they differ (which ledger field is the GitHub assignee is NOT CHECKED).
- `board_status`, `board_release`, `board_only`: the result of `drift_daily.kv_drift` on the same rows and board (one compare, not a copy).

A key whose KV read failed, a board or GitHub read that failed, or a row with no GitHub facts is a `NOT CHECKED: ...` line, never "no mismatch".

## Run it

GitHub facts come from `--github-json FILE`, made by the caller from Dum-E READ ops: `{ticket: {"issue": "open"|"closed", "pr": number|null, "pr_state": "open"|"merged"|"closed"|null, "owner": text|null}}`. The live GitHub read is not built in this tool (NOT CHECKED).

    python3 tools/reconcile_daily.py --kv --github-json FILE            # dry: prints, writes nothing
    python3 tools/reconcile_daily.py --kv --github-json FILE --write --report STATE/reconcile-daily.json

Last printed line: `reconcile-daily <date time Dubai> mode=<dry|write> rows=<n> mismatches=<n> not_checked=<n>`. When the exit is not 0 one JSON alert line follows: `{"exit": ..., "job": "reconcile_daily", "mismatches": ..., "not_checked": ..., "report": path or null}`.
Exit 0 = nothing to report; 1 = mismatches; 2 = something NOT CHECKED or bad arguments.

## The cron line (installing it is Jarvis's step)

    python3 tools/reconcile_daily.py --print-cron --state-dir STATE --repo-dir CHECKOUT [--python PATH] [--logs-dir DIR]

prints a comment (the one-time `mkdir -p LOGS`) and one crontab line at `0 1 * * *` (01:00 UTC = 05:00 Dubai) with `flock -n`. It installs nothing and writes nothing. The sender that carries the alert line to Jarvis is a separate step (NOT BUILT).
