# Build progress tick: install and operate

`tools/build_progress_tick.py` is the caller of `engine/bifrost/build_progress.py`. Each run it reads the tickets at stage 2 from the KV (read only, tower python), reads the named-test results of each from a file, hands them to `build_progress.step` and prints one line per ticket. It writes nothing and stops nothing.

## What one run prints

One line per stage 2 ticket, then one summary line:

    ticket <t> movement count <n> last <m>
    ticket <t> no movement count <n> last <m>
    ticket <t> baseline count <n>
    ticket <t> already done count <n>
    ticket <t> NOT CHECKED: <why>
    build-progress tickets=<n> not_checked=<n>

A results file that cannot be read, a ticket with no entry in it, or a bad entry is `NOT CHECKED`, never `no movement`. Exit 0 = every ticket checked, 2 = anything not checked. Dry is the only mode: `--apply` prints `REFUSED: --apply writes nothing: no writer is named` and exits 2.

The results file is `{"<ticket>": {"named": [...], "results": {"<test>": "pass"}, "hour": <int>, "history": [<int>, ...]}}`. The stop hour is read from `engine/rules/sweep.json`, not from the cron. Who produces the results file is not checked here (another row).

## Install (by hand; the tool installs nothing)

One crontab line, every 5 minutes, with a lock and a timeout (replace the upper-case words):

    */5 * * * * flock -n STATE/build-progress.cron.lock timeout -k 10 120 PYTHON CHECKOUT/tools/build_progress_tick.py --results STATE/build-results.json >> LOGS/build-progress.out 2>&1

Run `mkdir -p LOGS` once by hand first. The line never carries `--apply`.

## NOT CHECKED

Not run against the live KV, GitHub, Dum-E or the tower crontab. The tower python, timezone and the producer of the results file are not checked.
