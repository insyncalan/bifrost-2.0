# Reentry tick: install and apply (clark-plan #2111, G11)

`tools/reentry_tick.py` re-enters stopped tickets: with `--apply` it makes one compare-and-set `KVLedger.move` per entering stopped ticket (dry by default). It is run on a schedule by `tools/qa_tick_run.py --job reentry_tick` (the wrapper of `docs/qa-tick-install.md`; the cron minute is 43). The wrapper decides nothing and `tools/reentry_tick.py` is unchanged.

## Dry (installed first)

    python3 tools/qa_tick_run.py --print-cron --job reentry_tick --state-dir STATE [--python ~/wo/venv/bin/python] [--checkout DIR] [--logs-dir DIR]

It prints the `mkdir -p LOGS` comment and the hourly line, and installs nothing. The printed line never carries `--apply` (`--print-cron --apply` is REFUSED). Every dry run adds `{ts, job, mode, rc}` to `STATE/reentry_tick-runs.jsonl`.

## Apply

    python3 tools/qa_tick_run.py --job reentry_tick --state-dir STATE --python ~/wo/venv/bin/python --apply

The same gate as `qa_tick` and `read_tick`, in this order:

1. Stop file `STATE/reentry_tick.stop` present (any content): one line, mode `stopped`, exit 0, nothing run.
2. The last 3 lines of `STATE/reentry_tick-runs.jsonl`, after setting aside trailing apply lines with rc 0, must be clean dry runs (mode `dry`, rc 0), else `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2.
3. Lock `STATE/reentry_tick.lock` (non-blocking flock); held: `qa-tick-run busy: another run holds the lock, nothing done`, exit 0. The cron line also takes `STATE/reentry_tick.cron.lock`.
4. The tool runs as `tools/reentry_tick.py --kv [--queue F] [--facts F] [--lead L --have N --limit N] --apply`; its exit code (0, 2) is passed on and logged with mode `apply`.

Going live = a person changes the crontab line to add `--apply` after 3 clean dry runs. An apply run that worked (rc 0) keeps the gate open, so apply, apply, apply runs on; a failed apply (rc not 0) closes it until 3 clean dry runs follow. The wrapper turns nothing live by itself. Inputs (`reentry-queue.json`, `reentry-facts.json`) are as in `docs/qa-tick-install.md`.

## Stop

`touch STATE/reentry_tick.stop` stops the job; `rm` it to go on.

## NOT CHECKED

Not run against the live KV, GitHub or the tower crontab; whether `tools/reentry_tick.py --apply` works against live data is not checked; the owner who flips the switch is not named (Jarvis names it at install).
