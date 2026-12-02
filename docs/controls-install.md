# Controls (row 1924, piece A): pause, resume, hold, release, switch

One tool, `tools/controls.py`, for the safe hand controls of plan O3. This page covers the commands and the log. The drivers that read the pause and hold files (pickup, rework, sweep) and the `recheck` command are later pieces of the same row and are not in this page yet.

## Folders and files

| Path | What |
|---|---|
| `<CONTROLS>` | `--controls DIR`, else env `BIFROST_CONTROLS_DIR`, else `~/wo/state/bifrost-controls`. Absent = nothing paused, not live. |
| `<CONTROLS>/<job>.pause` | json `by`, `reason`, `at`; jobs `sweep` and `pickup`. |
| `<CONTROLS>/controls.live` | present = the controls are live. |
| `<CONTROLS>/controls-log.jsonl` | one json line per applied change: `ts`, `cmd`, `target`, `by`, `reason`, `before`, `after` (a live switch adds `evidence_sha256`, `evidence_lines`). |
| `<STATE>` (`--state-dir`) | the runners' own live files: `cut.apply`, `release-tick.apply`, `queue-tick.send`, `merge-failed.apply`. |

## Commands

Every changing command needs `--by NAME` and `--reason WORDS` (missing or blank: `REFUSED:`, exit 2). Without `--apply` it prints ONE line starting `WOULD ` and changes nothing. With `--apply` the log line is written first; a log that cannot be written changes nothing (exit 2).

    python3 tools/controls.py pause sweep --by <name> --reason <words> [--apply]
    python3 tools/controls.py resume sweep --by <name> --reason <words> [--apply]
    python3 tools/controls.py hold <N> <lead> --by <name> --reason <words> [--apply]
    python3 tools/controls.py release <N> --by <name> --reason <words> [--apply]

- `pause` and `resume` take `sweep` or `pickup` only. A second pause or a resume of a running job prints `noop`.
- `hold` and `release` read the KV row and make ONE guarded write on the revision read (`hold`, `hold_why` {by, reason, at}, `ts`, `by`, `dirty`). A missing row, a failed read or a changed revision is `NOT CHECKED` (exit 2, no write). Held by another value is `REFUSED` (exit 1). The same value, or a release of a row that is not held, is `noop`.
- While `controls.live` is absent, each applied command ends with: `recorded; the drivers are in shadow and do not honour it yet`.

## The live switch

    python3 tools/controls.py switch <job> live --by <name> --reason <words and time> --evidence <shadow lines file> --state-dir <STATE> --apply
    python3 tools/controls.py switch <job> shadow --by <name> --reason <words> --state-dir <STATE> --apply

Jobs: `controls`, `cut`, `release-tick`, `queue-tick`, `merge-failed`. `live --apply` needs `--evidence FILE` with at least 3 lines that are not blank. Refused with no file made: a job not in the list (the sweep caller, the merge tick and the READY driver caller have no live file yet: `REFUSED` by name), short or unreadable evidence, a runner file that is not in the checkout. `shadow` removes the file and needs no evidence. A switch to the state it is already in prints `noop`.

## NOT CHECKED

No command here was run on the tower. The tower folders, the KV guard accepting the field `hold_why`, and the drivers honouring pause and hold are NOT CHECKED until their own pieces are run there.
