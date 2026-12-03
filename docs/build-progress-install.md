# Build progress tick: install and operate

`tools/build_progress_tick.py` is the caller of `engine/bifrost/build_progress.py`. Each run it reads the tickets at stage 2 from the KV (read only, tower python), reads the named-test results of each from a file, hands them to `build_progress.step` and prints one result line per ticket (a ticket that stops adds a `would write:` or `written:` line). Dry, it writes nothing and stops nothing; the stop is written only through the stop switch (below).

## What one run prints

One result line per stage 2 ticket (a stop adds its `would write:` / `written:` / `already written:` line), then one summary line:

    ticket <t> movement count <n> last <m>
    ticket <t> no movement count <n> last <m>
    ticket <t> baseline count <n>
    ticket <t> already done count <n>
    ticket <t> NOT CHECKED: <why>
    build-progress tickets=<n> not_checked=<n>

Other lines that start with `NOT CHECKED:` (exit 2): `NOT CHECKED: build_progress_tick crashed (<Name>), nothing more done`, `NOT CHECKED: KV not read (<Name>)`, `NOT CHECKED: the ledger was not opened (<Name>)`, `NOT CHECKED: ticket <t>: the ledger refused BUILD_STOPPED (<reason>)`, and `ticket <t> NOT CHECKED: the ledger failed (<Name>)`.

A results file that cannot be read, a ticket with no entry in it, or a bad entry is `NOT CHECKED`, never `no movement`. Exit 0 = every ticket checked, 2 = anything not checked. Dry is the default: a ticket the step says to stop gets a `would write: ticket <t> BUILD_STOPPED hour <h>` line. `--apply` alone prints `REFUSED: --apply writes nothing: no writer is named` and exits 2.

The results file is `{"<ticket>": {"named": [...], "results": {"<test>": "pass"}, "hour": <int>, "history": [<int>, ...]}}`. The stop hour is read from `engine/rules/sweep.json`, not from the cron. Who produces the results file is not checked here (another row).

## Install (by hand; the tool installs nothing)

One crontab line, every 5 minutes, with a lock and a timeout (replace the upper-case words):

    */5 * * * * flock -n STATE/build-progress.cron.lock timeout -k 10 120 PYTHON CHECKOUT/tools/build_progress_tick.py --results STATE/build-results.json >> LOGS/build-progress.out 2>&1

Run `mkdir -p LOGS` once by hand first. The line never carries `--apply`.

## The stop switch

The stop is written only with `--apply --db LEDGER --switch FILE`, typed by a person. It writes BUILD_STOPPED for each stage 2 ticket whose step says stop, through `engine/bifrost/red_marker.py` (`red` and its BOARD_SET order at hour 5 only), with the time of the entry's `since` (the window start, whole seconds), so a second run writes nothing new (`already written: ...`). Without the switch file, or when it is missing, a folder, a symlink or a FIFO, it prints `REFUSED: --apply needs the stop switch file (a person makes it): <path>` and exits 2; the ledger is not opened. The cron line never carries `--apply` or `--switch`. To turn the stop off, remove the file. Writer output: `build_progress_tick writer=ledger-event`, then `written: ticket <t> BUILD_STOPPED hour <h>`.

The writer targets the sqlite ledger file. Whether a BUILD_STOPPED there moves the live KV row from stage 2 to 1 is NOT CHECKED (the same open point as exit_tick).

## NOT CHECKED

Not run against the live KV, GitHub, Dum-E or the tower crontab. The tower python, timezone and the producer of the results file are not checked.
