# Ready fixer: tower call site (row 1884, piece d)

`tools/ready_fix_tick.py` is the one runner for the tower sweep (sweep.json job `make_it_compliant`). It is DRY by default.

## Install (tower python: `~/wo/venv/bin/python`)

```
cd <repo>
~/wo/venv/bin/python tools/ready_fix_tick.py --kv                                   # dry: what drive would do, nothing written or sent
~/wo/venv/bin/python tools/ready_fix_tick.py --kv --apply --state ~/wo/state/ready-fix-state.json   # live
```

- Opens ITEMS and ISSUEBODY through `kv_ledger` (modules in env `BIFROST_WO`, default `~/wo`). `--db` is refused. Not reachable = one NOT CHECKED line, exit 2.
- Dry reads the stored ISSUEBODY copy and asks Dum-E nothing. `--apply` reads every body fresh as Dum-E `issue.get` (repo `plan`, requester `--requester`, default `jarvis`) and needs `--state` (saved atomically after every sweep: the escalation stays once per body).
- Kill switch: env `BIFROST_READY_FIX_LIVE=0|off|false|no|stop` (read at every sweep); the summary line says `fix=on|off`.
- The job to the owner of the row goes through `bifrost.notifier` with the `wo.py send` sender of `daily_cut.alert_jarvis`, outbox `--outbox` (default `<state>.outbox.db`). The move to Ready is not wired (listed as NOT CHECKED).
- Exit 0 clean, 1 something NOT CHECKED or a fix not written, 2 usage / unreadable state / KV or Dum-E not reachable.

NOT CHECKED here: the live KV, Dum-E (`issue.get` reply shape: the tool reads `_data[ticket].body` of the reply, else the ISSUEBODY copy only when its `fetched_at` is not older than the request), `wo.py send --from <requester>`, that `ledger_guard.write` accepts the raw ISSUEBODY bucket, the Dum-E allow rule for `issue.body.edit`, and that the row `owner` is the right owner of the job.
Also: `dume_store.py` says "Only the Dum-E consumer writes here" for ISSUEBODY; the fixer writes `history.*` and `wrote.*` keys there (ready_fix_live). The tower should confirm that.

## ready_hash vs the board review stamp

Verdict: DIFFERENT. Read in `~/wo/gates/ticket_lint.py` (the board lint, L1..L11):

- The board stamp is a line `REVIEW APPROVE <name> v<hex>` in the body or a comment: `ticket_lint.py:489` `found += re.findall(r"REVIEW APPROVE\s+\S+\s+v([0-9a-fA-F]{6,40})", t)`; L8 passes only when `stamp_matches(last, secs)` (`ticket_lint.py:495`); `review_status` (`:613`) gives CURRENT | STALE | NONE the same way.
- What it hashes (`:207`): `points_hash(secs)` = `sha1("NORMALISED-POINTS-v1\n" + norm_points(secs["points"]) + "\n" + words + "\n" + dod)`, i.e. numbered points + words + Definition of done (40 hex). The old stamps use `legacy_points_hash` (`:199`, sha1 of the raw text) or `hash-migrations.tsv` (`:231`).
- `ready_hash` of the KV row, written by `ready_fix_live.Adapters.restamp`, is `ready.five_items_hash(body)` = sha256 of the lines of the `## Five items` section only (`engine/bifrost/ready.py:34`, 64 hex).
- The word "five" does not occur in `ticket_lint.py` (grep -i five: no match); `ready_hash`/`five_items_hash` occur nowhere in `~/wo/*.py` or `~/wo/gates` (grep done on this box). `~/wo/ledger.py` has no `ready_hash` either.
- So: different text hashed, different algorithm, different place (a comment line vs a KV field). The restamp changes only `ready_hash` of the ITEMS row and sends no comment, so after a fix the board lint still reads STALE/NONE from the comments; the fix does not heal the board stamp. Pinned by `test_g11_ready_fix_tick.ReadyHashPin` (the restamp writes only that field and no `issue.comment`; with the tower file present, a stamp made from `ready_hash` is not CURRENT).
- BLOCKER for the install: the driver's `stamp` input (and the stage gate `gate0_record`, `tower-ref/ledger_guard.py:192`, which records the stamp state at the stage-0 move) reads the board stamp. Until the tower decides who writes the `REVIEW APPROVE ... v<points_hash[:8]>` line after a fix, or the driver is told that `ready_hash` is a separate hash, a fixed ticket can stay STAMP_STALE and go to the owner anyway. NOT CHECKED: `~/wo/ledger_guard.py` (not on this box; only the `tower-ref/` copy of 30-11 was read), and what the tower stage-0 gate compares today.
