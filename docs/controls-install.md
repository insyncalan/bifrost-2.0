# Controls (row 1924, piece A): pause, resume, hold, release, switch

`tools/controls.py` gives the safe hand controls of plan O3. The drivers that read these files and `recheck` are later pieces of the row.

## Files

- `<CONTROLS>`: `--controls DIR`, else env `BIFROST_CONTROLS_DIR`, else `~/wo/state/bifrost-controls`. Absent = nothing paused, not live.
- `<CONTROLS>/<job>.pause` (json `by`, `reason`, `at`; jobs `sweep`, `pickup`), `<CONTROLS>/controls.live`, `<CONTROLS>/controls-log.jsonl` (one json line per applied change: `ts`, `cmd`, `target`, `by`, `reason`, `before`, `after`; a live switch adds `evidence_sha256`, `evidence_lines`).
- `<STATE>` (`--state-dir`): the runners' live files `cut.apply`, `release-tick.apply`, `queue-tick.send`, `merge-failed.apply`.

## Commands

Each needs `--by NAME` and `--reason WORDS` (missing or blank: `REFUSED:`, exit 2). Without `--apply`: ONE line starting `WOULD `, nothing changes. With `--apply` the log line is written first; a log that cannot be written changes nothing (exit 2).

    python3 tools/controls.py pause|resume sweep|pickup --by <name> --reason <words> [--apply]
    python3 tools/controls.py hold <N> <lead> --by <name> --reason <words> [--apply]
    python3 tools/controls.py release <N> --by <name> --reason <words> [--apply]

`pause` twice, `resume` of a running job, the same `hold`, or `release` of an unheld row print `noop`. `hold` and `release` make ONE guarded write on the revision read (`hold`, `hold_why`, `ts`, `by`, `dirty`); a missing row, failed read or changed revision is `NOT CHECKED` (exit 2, no write); held by another value is `REFUSED` (exit 1). While `controls.live` is absent each applied command ends with `recorded; the drivers are in shadow and do not honour it yet`.

## The live switch

    python3 tools/controls.py switch <job> live --by <name> --reason <words and time> --evidence <shadow lines file> --state-dir <STATE> --apply
    python3 tools/controls.py switch <job> shadow --by <name> --reason <words> --state-dir <STATE> --apply

Jobs: `controls`, `cut`, `release-tick`, `queue-tick`, `merge-failed`. `live` needs `--evidence` with at least 3 lines that are not blank. Refused, no file made: another job (the sweep caller, merge tick and READY driver caller have no live file yet), short evidence, a runner file not in the checkout. `shadow` removes the file, no evidence.

NOT CHECKED: nothing here ran on the tower; the tower folders and the guard accepting `hold_why` are not checked.

## flip (row 2226)

`controls flip NAME on|off` goes only to the safe side: the stop files (`sweep.pause`, `pickup.pause`, `pickup-tick.stop`) are turned ON, the apply/live/send files (`controls.live`, `cut.apply`, `release-tick.apply`, `queue-tick.send`, `merge-failed.apply`) are turned OFF. A move to the live side is refused NOT CHECKED and names the existing command (`switch JOB live --evidence FILE`, at least 3 lines; `resume JOB`). `--by` must be plain ASCII. The flag file is written to a temporary name and renamed.
