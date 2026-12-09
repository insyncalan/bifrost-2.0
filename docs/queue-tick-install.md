# Queue tick: install and operate (row 1922)

`tools/queue_tick_run.py` is the scheduled entry of `tools/queue_tick.py` (row 1887), the only caller of the `queue` label that Mergify waits for. It changes neither the tick nor the merge itself. The tick opens the KV and the Dum-E client (tower python only), so a GitHub workflow cannot run it: the caller is the tower cron.

## What one run does

1. Takes the lock `queue-tick.lock` in `--state-dir`. A held lock: one line, `queue-tick-run busy: another run holds the lock, nothing done`, exit 0, nothing started.
2. Runs ONE command: `queue_tick.py --kv --check-name engine --repo insyncalan/bifrost-2.0 --state STATE/queue`. `--check-name` is always passed (the tick exits 2 without it; an empty `--check-name` is REFUSED, exit 2, nothing called). `--send` is added only when the file `STATE/queue-tick.send` exists.
3. Prints every line of the tick unchanged, then the run line: `queue-tick-run <date time Dubai> exit=<code> mode=<dry|send>`. A tick that exits 2 (KV, Dum-E client or done file not available), raises or takes over 540 s ends the run line with `not run`: it is NOT CHECKED, never clean.

Exit codes: the tick's own (0 clean, 1 refused rows, 2 not checked); 1 when `--state-dir` is not a folder.

## Shadow step (first, dry)

Without the send file the tick is dry: the label call is not made (rows say `would label`), and the tick never writes the KV, never writes a ledger event and never removes a label. It reads GitHub through read ops only. Read the result with:

    tail -n 20 LOGS/queue-tick.out

One line `queue <ticket> pr <n> <done|would label|not_ready|not_checked|REFUSED> <reason>` per stage-4 row, then `queue tick labelled=N would=N not_ready=N not_checked=N refused=N`.

Clean shadow run = run line `exit=0` and no `not run`, `not_checked=0`, `refused=0`, and every `would label` row checked by hand against its PR (READ APPROVE on the exact head, green `engine` check). Rule: 3 clean shadow runs in a row before live (same count as `docs/merge-tick-install.md`).

## Install (by hand; the tool installs nothing)

    python3 tools/queue_tick_run.py --print-cron --state-dir STATE --python PYTHON --repo-dir CHECKOUT [--logs-dir LOGS]

It prints a comment with `mkdir -p LOGS` (run it once by hand; the default is `STATE/logs`) and the line:

    */10 * * * * flock -n STATE/queue-tick.cron.lock timeout -k 10 600 PYTHON CHECKOUT/tools/queue_tick_run.py --state-dir STATE >> LOGS/queue-tick.out 2>&1 || echo "NOT CHECKED: queue-tick did not run or did not finish (lock held, timeout or error)" >> LOGS/queue-tick.out

Create the folder `STATE/queue` once (the done file `queue-done.json` lives there). The line never names the send file. Removal is by deleting the line from the crontab.

## Live step (second): ONE logged command

Only after: the 3 clean shadow runs, row 1894 merged on main (it makes the tick treat a CHANGES line in the colon form, or with a head, as blocking), and the release owner's go (a label puts a PR into the merge queue, so it is a merge action):

    touch STATE/queue-tick.send

The next run line says `mode=send`. Log the command, the time and the 3 shadow lines in one comms entry. The done file `STATE/queue/queue-done.json` (key `queue:<pr>:<head8>`) makes a rerun skip a labelled head. To go back to dry: `rm STATE/queue-tick.send`.

## Live proof

After the send file exists, read one stage 4 PR (N is its number):

    gh pr view N -R insyncalan/bifrost-2.0 --json labels

Pass rule: the label `queue` is on the PR within 10 minutes of the row reaching stage 4 with a READ APPROVE on the exact head and a green `engine` check (the cron cadence is every 10 minutes, the run timeout is 540 s). No `queue` label after 10 minutes, or a `queue` label on a PR without both, is a fail: go back to dry with the command above. This capture is made by hand on a real PR; no test runs it.

## NOT CHECKED

Not run against the live KV, GitHub or Dum-E. The tower crontab, timezone and python path are not checked. The Dum-E allow rule for `issue.label.add` and the shape of its reply are not checked.
