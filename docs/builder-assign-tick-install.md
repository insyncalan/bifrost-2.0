# Builder assign tick: how it is run (G11, row 2004)

`tools/builder_assign_tick.py` is the thin caller of `engine/bifrost/builder_assign.py`. It is run by the pickup caller or by hand. It installs nothing and schedules nothing.

## What one run does

Dry is the default. One run prints a dry JSON report of the `builder` each picked stage-1 ticket would get (the `builder` field only). It starts no session, makes no stage move and writes the `builder` field only, never `owner`. Nothing is written and nothing is sent.

Inputs:

- the tickets, positional: they come from the pickup plan (`tools/pickup_path.py`, the rows with action `pick`);
- `--head`: the full main sha the plan is read at;
- `--quote`: the pickup words and time;
- `--builders`: a JSON list of names the tower lead keeps. It is read as a regular file of at most 8 MiB. A FIFO, a folder, a symlink, a bigger file, bad UTF-8, NaN, JSON nested too deep or a value that is not a list is `NOT CHECKED` (exit 2), never a traceback or a hang.

`--head` and `--quote` change on every pick, so no fixed cron line can carry them.

## Exit codes

0: the report was printed with nothing NOT CHECKED. 2: anything NOT CHECKED, or a REFUSED line.

## The beat and why there is NO heartbeat JOBS key

Run as a script, the tool writes ONE heartbeat for job `builder_assign_tick` when `BIFROST_HEARTBEATS` is set: ok for exit 0, fail for exit 2. The exit code is not changed. With the variable unset nothing is written.

There is NO heartbeat JOBS key and no UNSCHEDULED entry: the tool runs on demand, so it has no interval. A made-up interval would make the panel call it late for a job nobody schedules, and an UNSCHEDULED entry would make every `heartbeat_tick` run exit 2. If a scheduled caller is built later, that row adds the JOBS key with the caller's own interval.

## Example line: `--print-cron`

    python3 tools/builder_assign_tick.py --print-cron --state-dir STATE --heartbeats FILE TICKET... --head SHA --quote TEXT [--builders FILE] [--python P] [--checkout C] [--logs-dir L]

It prints the `mkdir -p` comment, the comment `# example, run on demand, not a schedule:` and ONE example line, and writes nothing. Without `--state-dir`, `--heartbeats`, a ticket, `--head` and `--quote` it prints `REFUSED: --print-cron needs --state-dir, --heartbeats, a ticket, --head and --quote` (exit 2). The line has no time fields, so it is not a schedule, and it never carries `--apply` or `--outbox`. With state `/srv/bifrost/state`, tickets 1901 and 1902 it reads:

```
BIFROST_HEARTBEATS=/srv/bifrost/state/heartbeats.jsonl flock -n /srv/bifrost/state/builder-assign.cron.lock timeout -k 10 120 /usr/bin/python3 /srv/bifrost/clark/tools/builder_assign_tick.py 1901 1902 --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --quote 'pickup 1901 1902 at 2026-12-03 10:00' --builders /srv/bifrost/state/builders.json >> /srv/bifrost/state/logs/builder-assign.out 2>&1
```

## The live step

`--apply` stays REFUSED (`NOT CHECKED: --apply needs a notifier (none is wired in this tool), nothing written`, exit 2): the tower must wire a notifier first, which is not in this repo, and a person decides. The KV write is unchanged.

## Run wrapper and switch file

`tools/builder_assign_tick_run.py` runs the tool with the tickets, `--head`, `--quote`, `--builders` and the pickup input files given to it, unchanged and in the given order. `--state-dir DIR` is required and is read by the wrapper only. The switch file `builder-assign.apply` in that folder decides the mode: a regular file adds exactly one apply flag, no file is dry, a symlink, folder or FIFO is never opened and the run is dry with one `NOT CHECKED` line. The wrapper never creates the file and never passes the board order flag. One run prints every tool line, then `builder-assign-run <date time Dubai> mode=<dry|apply> exit=<code>`. The tool call has a 120 s timeout; a timeout or a raise is `NOT CHECKED` and exit 2. Exit 2 (`NOT CHECKED`) is also given for a tool exit outside 0, 1, 2, for exit 0 with no output and for exit 0 with a `NOT CHECKED` line, as the queue and pickup wrappers do. An abbreviation of `--state-dir`, `--python` or `--checkout` is refused (exit 2, the tool is not called).

## Proof

Two commands. First, a dry run (no apply flag); expect exit 0, `"shadow": true` in the report and `mode=dry` on the last line:

```
python3 tools/builder_assign_tick_run.py --state-dir STATE 1901 --head SHA --quote 'TEXT' --builders FILE --queue FILE
```

Second, after a person switched the tick on and a notifier is wired, read the row; expect `"builder": "<lead>"`:

```
kv-read get 1901
```

`kv-read` is `~/bin/kv-read` on the tower, not in this repo. The board Team part of the proof waits for N9.

## Kill switch

Delete the switch file; the next run is dry again:

```
rm STATE/builder-assign.apply
```

If a cron line was installed, remove it too (see Removal).

## Removal

Nothing is installed, so there is nothing to remove from this repo. If a person copied the example line into a crontab, delete that line; the heartbeat file keeps its old lines.

## NOT CHECKED

Who calls the tool with the tickets, head and quote (the caller of the tool: the pickup caller, a later row, or by hand), the notifier, and the tower python and KV. Not run against the live KV, GitHub, wo.py or a crontab.
