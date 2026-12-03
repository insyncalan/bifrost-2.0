# The tower state file (row 2048)

`tools/box_state.py` reads Prometheus on the tower and writes ONE JSON file of box health for Jarvis to read. It only reads: one HTTP GET per metric to the one `--prom` URL (`http://127.0.0.1:9090`, which scrapes node_exporter :9100 on each box). It writes nothing to a box and changes nothing in Prometheus.

## Run

    python3 tools/box_state.py --prom http://127.0.0.1:9090 --boxes ~/wo/state/boxes.txt --state ~/wo/state/box-state.json            # dry: prints, writes nothing
    python3 tools/box_state.py --prom http://127.0.0.1:9090 --boxes ~/wo/state/boxes.txt --state ~/wo/state/box-state.json --write    # writes the one file
    python3 tools/box_state.py --print-cron --prom http://127.0.0.1:9090 --boxes ~/wo/state/boxes.txt --state ~/wo/state/box-state.json  # prints the cron line, installs nothing

`--boxes` is a text file with one box name per line (or a JSON list). A name is letters, digits, `.`, `_`, `-`. The tool never guesses the list; Jarvis names the boxes.

## The file

Per box: `up`, `load_per_core`, `mem_free_pct`, `disk_free_pct`, `heartbeat_age_s` (each `{value, read_time}`) and `read_time`. Load per core is load1 over the CPU count, memory free % is MemAvailable over MemTotal, disk free % is avail over size of the root filesystem. `heartbeat_age_s` is the seconds since the box's last good scrape, not the kv-exporter job heartbeat.
A box with up 0, no up sample or an up sample older than 45 s is `up: false` with a `not_checked` text and null values: an old value is never shown as current. Prometheus unreachable: every box NOT CHECKED, exit 2, the existing file is left whole.
The file is written as a temp file in the same folder, read back, then `os.replace`d.

## Words

- `NOT CHECKED: box <name>: <why>`
- `box-state <ts Dubai> mode=<dry|write> boxes=<n> up=<n> not_checked=<n> written=<path or ->`
- `NOT CHECKED: state file <path>: <why>` (a failed write; the old file stays)
- `REFUSED: --prom <v>: <why>` and `REFUSED: --boxes <path>: <why>` (a bad flag)

Exit 0 = Prometheus answered (a box that is down is a reading); 2 = not checked or refused.

## Install (Jarvis, by hand)

Run `--print-cron`, make the state folder, and add the printed `*/5 * * * *` line with `crontab -e`. The tool installs nothing.

## NOT CHECKED

The live Prometheus, its metric and label names (the node_exporter defaults are used), and each box's node_exporter were not read from this box; the box list is Jarvis's.
