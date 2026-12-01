# Single ledger audit (Wanda, 01-12-2026 12:2x; Haiku inventory 12:15 + 12:17, my classification; contents not read line by line)

Rule: NATS KV ITEMS is the only ledger (Alan 30-11 23:25, 01-12 12:0x). A derived view is acceptable only if read-only and rebuilt from KV.

## Verdicts
| Store | Fact | Verdict | Action (owner) |
|---|---|---|---|
| p10run/shadow-copy.db (28-11) | event_log 1042, ticket_state 585 | PRIVATE COPY, dead | archive (Jarvis) |
| import-1.3.db x3 (26-11), ledger-copy-24-11.json, ledger-audit-gh/s3-25-11-*.json, backup-live-21-11/www-live/ledger.json, comms/tools/board-state.json (28-11) | old ledger copies | DEAD COPY | archive (Jarvis); Mac copy moved by Wanda |
| Mac comms/wanda-scratch-26-11/ (14 ledger*.json) | my 26-11 pulls | DEAD COPY | MOVED to /Users/alanmahon/dev.env/.archive-01-12/ (Wanda, 12:2x) |
| state/ledger-stage-changes.jsonl | last line 01-12 01:29 Dubai, writer ledger_stage_log.py, source 'snapshot-diff' | derived log, STOPPED | archive; confirm writer is not running (Jarvis) |
| state/notifier.db | tickets/event_log/ticket_state tables hold stage, ALL EMPTY (0 rows); outbox 1 | UNUSED second-ledger schema | drop the ticket tables or document outbox-only (Hawkeye, C3 owner) |
| pipeline/orders.db | orders 51 (row, stage, state), log 33829, live 01-12 08:11 | process queue with a stage COLUMN = possible copy | say whether stage is read from KV or stored (Jarvis); NOT CHECKED |
| state/bifrost/movements.jsonl | 3162 lines, live, written by bifrost_feed.py and ledger_stage_log.py | derived history cache (KV keeps 10 revisions) | keep ONLY if rebuilt from KV events; engine event log should replace it (Hawkeye, G11) |
| web/data/release.json, state/gate_results.json, state/views_check.json, state/rows.json + www/live/rows.json, state/board-releases.json, pr_open/pr_merged/prs.json | rebuilt every 3-15 min from KV or GitHub | DERIVED-OK (read-only views) | rows_truth writes the same file twice: check source (Jarvis); release.json has old stage names |
| KV keys _keeper_reads, _keeper_prs, _keeper_meta (feeds_cycle, prs_from_dume) | written into ITEMS bucket by Keeper helpers | in KV, retire at Keeper-off cutover (1825) | Cap/Jarvis |
| keeper.py state file (json.load(open(ST))) | Keeper's own state | PRIVATE until Keeper off | retire at cutover (1825) |
| backfill_gates.py --db / import sqlite3 (line 18, 24) | sqlite path still in code; gh_state_write.py already refuses sqlite | CODE PATH to remove | Hawkeye PR |
| duplicate trees: wo-keeper-fix-25-11, wo-test-pr-edit/wo, bifrost-2.0.bak-30-11-1530, bifrost-main-0210/tower-ref (bifrost_feed.py in 3 places) | code copies | confusion risk, not ledger | archive after confirming nothing runs from them (Jarvis) |
| board Status field, Release field | GitHub board | published view, ledger is truth | no change |

NOT CHECKED: contents of orders.db stage column source; rows_truth source; whether ledger_stage_log.py is scheduled; Mac scan covers dev.env maxdepth 4 only; lead boxes Cap/Stark/Hawkeye/Parker private copies (not scanned).
