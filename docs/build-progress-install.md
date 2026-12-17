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

Row 2365 (Alan 17-12 ~01:05, "yes on row 2178"): a NOT CHECKED ticket is printed and skipped; the exit is 0 when at least one ticket was checked, and 2 only when nothing was checkable (every row NOT CHECKED), a stop write failed in `--apply`, or the tick deadline was hit.

Other lines that start with `NOT CHECKED:` (exit 2): `NOT CHECKED: build_progress_tick crashed (<Name>), nothing more done`, `NOT CHECKED: KV not read (<Name>)`, `NOT CHECKED: the ledger was not opened (<Name>)`, `NOT CHECKED: ticket <t>: the ledger refused BUILD_STOPPED (<reason>)`, and `ticket <t> NOT CHECKED: the ledger failed (<Name>)`.

A results file that cannot be read, a ticket with no entry in it, or a bad entry is `NOT CHECKED`, never `no movement`. Exit 0 = every ticket checked, 2 = anything not checked. Dry is the default: a ticket the step says to stop gets a `would write: ticket <t> BUILD_STOPPED hour <h>` line. `--apply` alone prints `REFUSED: --apply writes nothing: no writer is named` and exits 2.

The results file is `{"<ticket>": {"named": [...], "results": {"<test>": "pass"}, "hour": <int>, "history": [<int>, ...]}}`. The stop hour is read from `engine/rules/sweep.json`, not from the cron. Who produces the results file is not checked here (another row).

## Install (by hand; the tool installs nothing)

One crontab line, every 5 minutes, with a lock and a timeout (replace the upper-case words):

    */5 * * * * flock -n STATE/build-progress.cron.lock timeout -k 10 120 PYTHON CHECKOUT/tools/build_progress_tick.py --results STATE/build-results.json >> LOGS/build-progress.out 2>&1

Run `mkdir -p LOGS` once by hand first. The line never carries `--apply`.

## The stop switch

The stop is written only with `--apply --kv --runlog FILE --switch FILE --bundle-dir DIR`, typed by a person. Row 2336 retired the SQLite path: `--db` is REFUSED (`REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written`, exit 2), and a run with neither `--kv` nor `--db` is `NOT CHECKED: --kv is required`, exit 2. No BUILD_STOPPED event and no red order are written any more (they were SQLite writes); the stop is the bundle and the guarded KV move below. Without the switch file, or when it is missing, a folder, a symlink, a FIFO or an empty file, it prints `REFUSED: --apply needs the stop switch file (a person makes it): <path>` and exits 2; nothing is opened. The cron line never carries `--apply` or `--switch`. To turn the stop off, remove the file.

### The row goes back from 2 to 1 (row 2136, part b)

With `--apply --kv --runlog FILE --switch FILE --bundle-dir DIR` a stop sends the row back, in this order, inside the same tick (no second emitter in the sweep): (0) before anything is written: the once-file and the branch are checked; (1) the KV row is read once and must be at engine stage exactly 2 (stage 3, 4, 4R, an old-numbered row or no row is `NOT CHECKED`, nothing bundled, nothing moved); (2) `git bundle create -- DIR/build-stop-<t>-<since>.bundle <branch>` runs (DIR is made absolute) in the checkout (`--repo`, default this checkout; the argv is `gate_fail_orders.plan_bundle`); (3) only when the bundle exited 0 the row moves 2 -> 1 through `back_move.run_kv(kvl, t, "1", apply=True)` (the guarded path, never a direct KV write; the move is pinned to the revision read with `if_rev`, so a row changed in between is `NOT CHECKED` and nothing is moved); (4) the once-file. The results entry needs `branch` (a branch name); an absent or unreadable branch, or no `--bundle-dir`, is `NOT CHECKED` and moves nothing. Lines: `bundled: ticket <t> <path>`, `applied <t>: KV stage 2 -> 1`, then `written: ticket <t> BUILD_STOPPED hour <h>`.

The once-key is `<t>:BUILD_STOPPED:<since>`, a file `DIR/build-stop-<t>-<since>.done` made only after the bundle and the move both went through; a rerun then prints `already written:` and bundles and moves nothing. A failed bundle or a refused move records nothing, so the next run retries both.

Row 2314 and row 2342, `--kv`: the row carries the key `<t>:BUILD_STOPPED:<since>`; one write per stopped row. `--kv --apply` is REFUSED without `--runlog` and 3 clean dry runs (row 2342). Writer line `build_progress_tick writer=kv-ledger`. Without the switch file: the same REFUSED line, exit 2, nothing written. Not checked: the live KV and that the Dum-E identity may write it.

Dry (no `--apply`) prints `would bundle:` and `would move:` lines and runs nothing. The cron line stays without `--apply`. Not checked: that the `back_move.run_kv` path is the Dum-E identity, the live KV, the tower, a real bundle on a live branch, and the producer of `branch` in the results file.

## NOT CHECKED

Not run against the live KV, GitHub, Dum-E or the tower crontab. The tower python, timezone and the producer of the results file are not checked.
