# Heartbeat tick: install and operate (G11)

`tools/heartbeat_tick.py` reads the beat file and tells the lead about each missed job, one note per job per Dubai day. It is dry by default. This page turns nothing live: a person does that after 3 clean dry runs.

## What one run does

1. `--help` aside, `--file FILE` is the beat file. A file `FILE.off` ends the run with one line, exit 0. A held `FILE.lock` (non-blocking flock) ends it with one line, exit 0.
2. It reads the beats, lists each missed job (`missed: ...`) and each job it cannot judge (`NOT CHECKED: ...`).
3. Dry: one `would send to <lead>: <text>` line per missed job; nothing is sent, no outbox row is written.
4. One summary line: `heartbeat tick missed=<n> not_checked=<n> sent=<n>`.

## Exit codes

0 nothing missed and nothing NOT CHECKED; 1 a missed beat; 2 anything NOT CHECKED or REFUSED (2 wins over 1).

## The beat file

The tick writes a beat of its own (job `heartbeat_tick`, every 10 minutes) only when `BIFROST_HEARTBEATS` is set. Set it as a crontab variable line above the cron line, to the same file as `--file`:

    BIFROST_HEARTBEATS=/path/to/beats.jsonl

## Print the cron line

    python3 tools/heartbeat_tick.py --print-cron --file BEATS --outbox OUTBOX --state STATE [--python PATH] [--logs-dir DIR] [--checkout DIR]

It prints 2 lines and writes nothing: a `mkdir -p` comment (run it once) and the cron line:

    */10 * * * * flock -n BEATS.cron.lock timeout -k 10 120 python3 CHECKOUT/tools/heartbeat_tick.py --file BEATS --outbox OUTBOX --state STATE >> LOGS/heartbeat-tick.out 2>&1

The line never carries `--live` or `--send-cmd`. The run is killed at 120 s inside the flock, so a stuck run frees the lock.

## Step 1: dry

Install the line above. Every dry run with `--state STATE` counts in `STATE` (`{"clean_dry": n}`): exit 0 or 1 adds 1, exit 2 sets it back to 0. A run that ends at `FILE.off` or at a held lock counts nothing and resets nothing. Read the `would send` lines in the log until 3 runs in a row were clean.

## Step 2: live (a person)

A person edits the crontab line and adds `--live --send-cmd '["..."]' --deadline "..."`. The live path is closed unless all hold: `--live`, a valid `--send-cmd`, `--outbox`, `--deadline`, `--state` with clean_dry at least 3, and no `FILE.live-stop`. Otherwise the run is REFUSED, exit 2, nothing opened or sent: `REFUSED: --live needs 3 clean dry runs in the state file (have N)`.

`--send-cmd` is a JSON argv list (never a shell string), run without a shell, 60 s timeout. For each note the command reads one JSON line on stdin, `{"key": ..., "text": ..., "to": ...}` (sorted keys), and exits 0 when the note was sent. Another exit code, a timeout or a missing binary leaves the note pending: the run prints `NOT CHECKED: note for <job>: <status>` and exits 2. A second run on the same Dubai day sends nothing again for the same job. A state file that cannot be read (folder, fifo, symlink, over 1 MiB, bad UTF-8, NaN, wrong shape) is `NOT CHECKED: the state file cannot be read`: live is refused, a dry run still prints its notes and exits 2.

## Stop

`touch FILE.live-stop`: the next `--live --send-cmd` run sends nothing, prints `heartbeat-tick live is stopped: FILE.live-stop exists, running dry`, the `would send` lines, and sets clean_dry back to 0. `rm` it, then 3 clean dry runs, to go live again. `touch FILE.off` switches the whole tick off.

## Removal

Delete the cron line (and the `BIFROST_HEARTBEATS` line if nothing else uses it). The files `FILE.lock`, `FILE.cron.lock`, `STATE` and the outbox stay; remove them by hand if wanted.

## NOT CHECKED

The tower sender command (what it is, which op it calls; it must match the stdin contract above), the crontab, the tower python and the beat file path. The notifier sends a failed note to the escalation leads through the same command: up to 3 attempts per missed job per run, each bounded by 60 s inside the 120 s timeout; not checked against the real command. This repo holds no sender, no notifier client and no Dum-E client.
