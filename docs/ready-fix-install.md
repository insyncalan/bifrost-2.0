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

NOT CHECKED here: the live KV, Dum-E (`issue.get` reply shape: the tool reads `_data[ticket].body` of the reply only: no body in the reply is NOT CHECKED, the stored copy is never a fallback inside the compare-and-set), `wo.py send --from <requester>`, that `ledger_guard.write` accepts the raw ISSUEBODY bucket, the Dum-E allow rule for `issue.body.edit`, and that the row `owner` is the right owner of the job.
Also: `dume_store.py` says "Only the Dum-E consumer writes here" for ISSUEBODY; the fixer writes `history.*` and `wrote.*` keys there (ready_fix_live). The tower should confirm that.

## ready_hash vs the board review stamp

Verdict: DIFFERENT. Read in `~/wo/gates/ticket_lint.py` (the board lint, L1..L11):

- The board stamp is a line `REVIEW APPROVE <name> v<hex>` in the body or a comment: `ticket_lint.py:489` `found += re.findall(r"REVIEW APPROVE\s+\S+\s+v([0-9a-fA-F]{6,40})", t)`; L8 passes only when `stamp_matches(last, secs)` (`ticket_lint.py:495`); `review_status` (`:613`) gives CURRENT | STALE | NONE the same way.
- What it hashes (`:207`): `points_hash(secs)` = `sha1("NORMALISED-POINTS-v1\n" + norm_points(secs["points"]) + "\n" + words + "\n" + dod)`, i.e. numbered points + words + Definition of done (40 hex). The old stamps use `legacy_points_hash` (`:199`, sha1 of the raw text) or `hash-migrations.tsv` (`:231`).
- `ready_hash` of the KV row, written by `ready_fix_live.Adapters.restamp`, is `ready.five_items_hash(body)` = sha256 of the lines of the `## Five items` section only (`engine/bifrost/ready.py:34`, 64 hex).
- The word "five" does not occur in `ticket_lint.py` (grep -i five: no match); `ready_hash`/`five_items_hash` occur nowhere in `~/wo/*.py` or `~/wo/gates` (grep done on this box). `~/wo/ledger.py` has no `ready_hash` either.
- So: different text hashed, different algorithm, different place (a comment/body line vs a KV field). The KV `ready_hash` stays the engine's own bookkeeping and is NOT the board stamp.
- RESOLVED by the PM ruling (Q5 of clark-plan #1884; Jarvis 18:14 and 18:24) with a REVIEW GATE: the driver restamps after its own re-lint passes, no new human read, by writing `REVIEW APPROVE ready-fix v<points_hash of the fixed body>` (never a person's name), but only as a CARRY-OVER of a prior human approval: the last stamp line of the body is by a name other than `ready-fix` and its hash equals the points hash of the body BEFORE the fix. No stamp line (a first approval), the fixer's own stamp that is not current (never chained) or a stale stamp = no write and one escalation per body sha; a stamp that already matches the points hash now = no write. The five-item block is not a section of its own in the tower hash (it joins the section above it), so repairing it can move the hash: that is the case the write covers. Built in `engine/bifrost/review_stamp.py` (`decide`, `StampAdapters.restamp`: the same guarded body edit as the fix, with history and wrote markers) and `engine/bifrost/points_hash.py` (a pure port of `points_hash` and its helpers, `ticket_lint.py:28-210`; pinned against the tower function and literal vectors). `REVIEW APPROVE` is matched with the regex of `ticket_lint.py:489`.
- Pinned by `test_g11_ready_fix_tick.ReadyHashPin` (the KV restamp alone writes only that field) and `test_g11_review_stamp` (first approval, chained, stale, restamp after the re-lint, unchanged hash).
- NOT CHECKED: a REVIEW APPROVE line that exists only in a ticket comment is not seen (the board lint takes the LAST stamp of body then comments, `ticket_lint.py:489-496`: a later stale comment stamp still fails L8); the legacy raw-text hash and `hash-migrations.tsv` are not ported (a legacy stamp that the tower still accepts is rewritten to the new form); `~/wo/ledger_guard.py` (not on this box; only the `tower-ref/` copy was read) and what the tower stage-0 gate compares today.
