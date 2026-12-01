# keeper_off dry run, stage 2 (row 1825, C13): 01-12 Dubai

Base: origin/main a710ae5. Dry only: no --apply, no live KV, ledger, GitHub or board write. Sheet: docs/keeper-off-run.md.
Inputs: rows-in.json from `ledger.py list --json` (read), merged.json from `gh pr list -R insyncalan/clark --state merged` (read, 1000 limit). Both read ok.

## make_rows.py
`rows=792 old_merged=392` (exit 0). File outside the repo, under /tmp/claude-1000/c13dry.

## Steps (tool run, `--run --expect 792 --state-dir /tmp/claude-1000/c13dry/state`, exit 2)
- A: ok | all four on origin/main: W9-4a, W9-4b, W9-4c, W9-4i
- B: NOT CHECKED | no keeper.py line in the crontab (this host is not the tower; crontab has 0 keeper lines)
- C: not run by the tool (stops at B). By hand: crontab here has no run-feed line; ~/bifrost-shadow-v2/logs/feed.out and feed-clark.out do not exist. NOT CHECKED (tower).
- D: not run by the tool (stops at B). By hand, same command as the sheet without --apply, sqlite db = empty file in /tmp (not the tower ledger): exit 0, rows 792 = expect 792.
- D with --kv (dry): NOT CHECKED, exit 2, "live KV not reachable: ledger.py / ledger_guard.py not found in /home/creaite/wo"

## Blockers on origin/main
- W9-4a: 3cad873 W9-4a: the daily cut reads GitHub through the Dum-E read ops, no Keeper snapshot (#444)
- W9-4b: b02af3d W9-4b: the Dum-E key of events.list is a hash, not the repo and the ETag (#450); also db1ba31 W9-4b: event poller for the Collector (#445)
- W9-4c: 4562804 W9-4c: follow-up on w9-4e (#451)
- W9-4i: b7bb8f3 W9-4i: board writer (project.field.set) for after Keeper stops (#470)

## Not run
- E to I (Keeper off, --apply, verifier, first checks, rollback): not run by this dry run, and the tool has no real adapter (--go and --rollback exit 2). docs/plan-v2.0.md:108 records W9-4 Keeper off as done 29-11 01:32:54 (a tower fact from Jarvis, not re-checked here), so E to I ran then; a new run would need Alan's go, relayed by Jarvis.
- B and C need the tower crontab and feed logs; D on the real ledger needs the tower sqlite or the live NATS bucket.

## Output
```
A: ok | all four on origin/main: W9-4a, W9-4b, W9-4c, W9-4i | git log origin/main --oneline | 01-12 04:38 Dubai
B: not_checked | no keeper.py line in the crontab | crontab -l (tower), keeper.py lines | 01-12 04:38 Dubai
{"applied": false, "created": 792, "duplicate": 0, "old_merged": 392, "refused": [], "rows": 792, "stages": {"0": 792}}
NOT CHECKED: live KV not reachable: ledger.py / ledger_guard.py not found in /home/creaite/wo
```
(the B line above is this host's crontab, which is not the tower's; the tower's keeper line is in the next section)

## Tower facts (Jarvis, `crontab -l` on the tower, 01-12 04:42 Dubai; relayed to me, I did not run it)

- B: the tower `keeper.py` crontab line is `#PAUSED-23-11` (commented out since 23-11), so no live Keeper cron is running.
- C: the v2 feed lines are `#STOPPED-SQLITE-01-12`; their logs were last written 01:33 and 00:19.
- The live feed is `bifrost_feed.py`, every 15 minutes.
- Steps B and C therefore read: B paused, C v2 feed stopped, live feed running. B agrees with docs/plan-v2.0.md:108 (the keeper cron paused, done 29-11). The B line in Output (NOT CHECKED) came from this host, not the tower, and is superseded by this tower fact. Still NOT CHECKED by me: the cron lines themselves and the log tails.
