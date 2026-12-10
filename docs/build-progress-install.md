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

The stop is written only with `--apply --db LEDGER --switch FILE`, typed by a person. It writes BUILD_STOPPED for each stage 2 ticket whose step says stop, through `engine/bifrost/red_marker.py` (`red` and its BOARD_SET order at hour 5 only), with the time of the entry's `since` (the window start, whole seconds), so a second run writes nothing new (`already written: ...`). Without the switch file, or when it is missing, a folder, a symlink, a FIFO or an empty file, it prints `REFUSED: --apply needs the stop switch file (a person makes it): <path>` and exits 2; the ledger is not opened. The cron line never carries `--apply` or `--switch`. To turn the stop off, remove the file. Writer output: `build_progress_tick writer=ledger-event`, then `written: ticket <t> BUILD_STOPPED hour <h>`.

The writer targets the sqlite ledger file.

### The row goes back from 2 to 1 (row 2136, part b)

With `--apply --db LEDGER --switch FILE --bundle-dir DIR` a stop also sends the row back, in this order, inside the same tick (no second emitter in the sweep): (0) before anything is written: the once-file and the branch are checked; (1) the KV row is read once and must be at engine stage exactly 2 (stage 3, 4, 4R, an old-numbered row or no row is `NOT CHECKED`, nothing bundled, nothing moved); (2) `git bundle create -- DIR/build-stop-<t>-<since>.bundle <branch>` runs (DIR is made absolute) in the checkout (`--repo`, default this checkout; the argv is `gate_fail_orders.plan_bundle`); (3) only when the bundle exited 0 the row moves 2 -> 1 through `back_move.run_kv(kvl, t, "1", apply=True)` (the guarded path, never a direct KV write; the move is pinned to the revision read with `if_rev`, so a row changed in between is `NOT CHECKED` and sqlite is not touched); (4) only after the move is confirmed the `BUILD_STOPPED` event is written (row 2155: the event used to come first, and a row that turned stage 3 between the read and the move left sqlite at stage 1 against a KV at stage 3); (5) the once-file. The results entry needs `branch` (a branch name); an absent or unreadable branch, or no `--bundle-dir`, is `NOT CHECKED` and moves nothing. Lines: `bundled: ticket <t> <path>`, `applied <t>: KV stage 2 -> 1`, then `written: ticket <t> BUILD_STOPPED hour <h>`.

The once-key is `<t>:BUILD_STOPPED:<since>`, a file `DIR/build-stop-<t>-<since>.done` made only after the bundle and the move both went through; a rerun then prints `already written:` and bundles and moves nothing. A failed bundle or a refused move records nothing, so the next run retries both. The KV move and the sqlite event are two writes in two stores and cannot share one transaction, so the KV move comes first. When the move fails nothing is written. When the event write fails after the move the line is `ticket <t> NOT CHECKED: the KV row moved to stage 1 ... the BUILD_STOPPED event was not written`, exit 2: the KV is at stage 1 and sqlite still at stage 2; the ticket is no longer at KV stage 2, so a rerun does not pick it up and the operator writes the event by hand (the same `--apply` path with the ticket's results entry needs the KV at stage 2, so it is a hand repair of the ledger). This holds only for a failure of the bundle or of the move itself: `--apply` without a usable `--bundle-dir` is `REFUSED` (exit 2) before the ledger is opened, and the branch and the KV stage 2 are checked before the event is written, so a misconfigured run or a stage 3 row writes nothing (0 event_log rows, 0 outbox rows).

Row 2314, `--kv`: `--apply --kv --switch FILE --bundle-dir DIR` (no `--db`) writes BUILD_STOPPED to the KV ledger only: the bundle and the guarded `back_move.run_kv` move 2 -> 1 (the row carries the key `<t>:BUILD_STOPPED:<since>`; one write per stopped row), then the once-file; no sqlite event and no red order (add `--db` for those). Writer line `build_progress_tick writer=kv-ledger`, then `written: ticket <t> BUILD_STOPPED hour <h>`. Without the switch file: the same REFUSED line, exit 2, nothing written. Not checked: the live KV and that the Dum-E identity may write it.

Dry (no `--apply`) prints `would bundle:` and `would move:` lines and runs nothing. The cron line stays without `--apply`. Not checked: that the `back_move.run_kv` path is the Dum-E identity, the live KV, the tower, a real bundle on a live branch, and the producer of `branch` in the results file.

### The SPLIT line (row 2155)

`SPLIT: sqlite stage 1, KV stage <s>, ticket <t>` (one line, then `ticket <t> NOT CHECKED: ... a SPLIT ...`, exit 2, nothing written, nothing bundled, nothing moved) means the sqlite ledger already holds `BUILD_STOPPED` for the ticket (sqlite stage 1) while the KV row is at a stage above 2. The current order cannot make this split (the event follows the confirmed move); it is what the earlier order left behind when the row turned stage 3 between the read and the move (event and BOARD_SET orders written, bundle made, no `.done`). The tool does not repair it. What the operator does: look at the ticket in the KV (it is the truth for where the row is now); if the row really is at stage 3 or later, the stop is stale: a person decides whether the ticket stays there and, if so, takes the stale `BUILD_STOPPED` event and its pending `BOARD_SET` orders out of the ledger by hand or leaves them and tells the Product Manager; the bundle file `build-stop-<t>-<since>.bundle` can be deleted. Do not move the KV row back by hand to match sqlite. Not repaired here: a stage 3 ticket that is no longer in the stage 2 list is never looked at by this tool, so the line shows only on a run that still lists the ticket at stage 2.

## NOT CHECKED

Not run against the live KV, GitHub, Dum-E or the tower crontab. The tower python, timezone and the producer of the results file are not checked.
