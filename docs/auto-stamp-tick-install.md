# Auto stamp tick: install and operate (G11, row NEW-N14a)

`tools/auto_stamp_tick.py` is the caller of `engine/bifrost/auto_stamp.drive`. It runs in SHADOW by default: nothing is written or sent. Nothing here installs anything and nothing goes live by itself.

## What one run does

1. Reads the facts file (`--facts`): a json list of `{ticket, body, lead, lint: [{code, ok}], expected: [codes]}`. The lint verdicts come from the facts file: this tick does not run `ticket_lint` or `ready_lint` itself, the tower side must run the same lint code as the stage 0 gate and hand the verdicts in. A missing code is "not checked", never a pass.
2. Reads the state file (`--state`): json `{done: [keys], clean_dry: n}`. A missing state file is `{done: [], clean_dry: 0}`. `done` keys make a ticket and hash stamped (and its job sent) once. `clean_dry` counts shadow runs with a readable facts file and no ticket not checked: +1 per clean run, back to 0 otherwise.
3. Prints one line per ticket (`stamp`, `job` or `not checked`) and a `summary shadow: ...` line.

Both files are read safely: a regular file of at most 8 MiB. A FIFO, a symlink, a folder, bad UTF-8, `NaN`, json nested too deep or a bigger file is `not checked: the facts file is not readable, nothing written` (or `the state file`), exit 2, never a hang or a traceback. A state file that is a FIFO is left as it is (never replaced).

## Exit codes and the beat

Each run writes ONE heartbeat to the file named by `BIFROST_HEARTBEATS` (job `auto_stamp_tick`, `heartbeat.JOBS` interval 600 s, every 10 minutes).

Exit 0 = nothing owed, 1 = some ticket got a job, 2 = anything not checked. An exit 1 is an ok beat, not a failure; only exit 2 is a fail beat.

| Exit | Meaning | Beat |
| --- | --- | --- |
| 0 | nothing owed, or all done | ok beat |
| 1 | some ticket got a job (the tool ran and reported) | ok beat |
| 2 | anything not checked, usage error, a file not readable, live gate not met | fail beat |

## Print the cron line (`--print-cron`)

    python3 tools/auto_stamp_tick.py --print-cron --facts F --state S --heartbeats H [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: the `mkdir -p LOGS` comment (run it once; LOGS defaults to the folder of S) and the line every 10 minutes, run under `flock -n` and `timeout -k 10 120`. A call without `--facts`, `--state` or `--heartbeats` is `REFUSED: --print-cron needs --facts, --state and --heartbeats`, exit 2. The line never has `--live`, `--requester`, `--write-cmd` or `--send-cmd`, even when they are given. Example (checkout `/opt/clark`):

```
# once, by hand, before installing the line below: mkdir -p /var/bifrost
*/10 * * * * BIFROST_HEARTBEATS=/var/bifrost/heartbeats.jsonl flock -n /var/bifrost/auto-stamp-state.json.cron.lock timeout -k 10 120 python3 /opt/clark/tools/auto_stamp_tick.py --facts /var/bifrost/auto-stamp-facts.json --state /var/bifrost/auto-stamp-state.json >> /var/bifrost/auto-stamp-tick.out 2>&1
```

## Step 1: dry (shadow)

Install the printed line by hand. Let it run until the state file says `clean_dry` 3 (3 clean dry runs). Until the facts producer exists the line runs with `the facts file is not readable`, exit 2 (a fail beat); that is expected.

## Step 2: live (typed by a person)

Only after 3 clean dry runs, a person edits the crontab line and adds:

    --live --requester NAME --write-cmd JSON --send-cmd JSON

`--write-cmd` and `--send-cmd` are JSON argv lists (never a shell string); the stamp or job is given as one JSON line on stdin. An exit code other than 0, a timeout or a missing binary is not checked and the key is not marked done. The tool's own gate (`clean_dry` at least 3) stays. `--print-cron` never prints these words.

## Removal

Remove the line from the crontab (`crontab -e`), then `rm S.cron.lock`. The state file may stay.

## NOT CHECKED

The facts producer (the tower side; no producer on main), the real write and send commands, the tower crontab, the python path and the exact `BIFROST_HEARTBEATS` file the panel reads. Whether the 600 s interval fits the producer's own cadence. Not run against the live KV, GitHub, wo.py or a real crontab.
