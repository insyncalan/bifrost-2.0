# recheck: check ticket N again (row 1924, piece C)

    python3 tools/recheck.py <N> --by NAME [--bodies FILE] [--stamps FILE] [--controls DIR]

| Input | Where it comes from | Not given or not read |
|---|---|---|
| row | the live KV, read only | NOT CHECKED |
| body | `--bodies` JSON `{"<ticket>": "<body>"}` | NOT CHECKED |
| stamp | `--stamps` JSON `{"<ticket>": "<five-items hash>"}` | NOT CHECKED |
| log | `<controls>/controls-log.jsonl` (`--controls`, else env `BIFROST_CONTROLS_DIR`, else `~/wo/state/bifrost-controls`) | NOT CHECKED, exit 2 |

Output: one line per check (stage, lint, hash, stamp), then the last line `PASS` (exit 0), `FAIL` (exit 1) or `NOT CHECKED` (exit 2). FAIL wins over NOT CHECKED. A row at engine stage 2 or later never passes. Nothing is written to the KV; one log line holds the verdict.

Wiring `recheck` as a subcommand of `tools/controls.py` is a one-line follow-up after piece A merges.

NOT CHECKED: a run on the tower (KV, folders); the reply of the Dum-E `issue.get` read (this tool takes `--bodies` instead); where the tower keeps the stamp state.
