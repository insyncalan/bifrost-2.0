# Bifrost 2.0 owner-switch table (G11, row 2059)

This table is the go record for the jobs whose owner `docs/bifrost-go-live.md` still lists as unnamed. The switch is set by the named owner, never by the builder of the job.

Rule for the owner and go cells: a person or role is written here only when a file or a comment quotes it (the go as `Project owner DD-MM HH:MM "words"`, relayed by the delivery head). No such quote was found for any row on the build day (03-12), so every owner and go cell still reads "owner to confirm". A later row fills a cell when the delivery head relays the project owner's go; nothing here flips a switch.

Owner before and after: "owner before" is the owner cell of the go-live doc today ("owner to confirm"). "owner after" has no named owner for any row, because no file or comment names one; it stays "owner to confirm" until one is quoted. The evidence column names the tool, install doc and job table each switch comes from.

Roster for the owner cell: release lead, board lead, pickup lead.

| job | switch | owner before | owner after | go from the project owner | trigger or evidence |
|---|---|---|---|---|---|
| `feed_events` | BIFROST_FEED_INTAKE_LIVE=1 with --kv --apply | owner to confirm | owner to confirm | owner to confirm | tool `tools/feed_events.py`; install doc none; go-live job table |
| `ledger_recompute_daily` | none (read-only) | owner to confirm | owner to confirm | owner to confirm | tool `tools/ledger_recompute_daily.py`; install doc none; go-live job table |
| `rework_tick` | --apply (see install doc) | owner to confirm | owner to confirm | owner to confirm | tool `tools/rework_tick.py`; install doc docs/rework-tick-install.md; go-live job table |
| `qa_tick` | --apply (see install doc) | owner to confirm | owner to confirm | owner to confirm | tool `tools/qa_tick.py`; install doc docs/qa-tick-install.md; go-live job table |
| `read_tick` | --apply (the flag in the tool docstring; no install doc yet) | owner to confirm | owner to confirm | owner to confirm | tool `tools/read_tick.py`; install doc none; go-live job table |
| `reentry_tick` | --apply (row 2061; docstring: one compare-and-set write per stopped ticket; dry by default; no install doc yet) | owner to confirm | owner to confirm | owner to confirm | tool `tools/reentry_tick.py`; install doc none; go-live job table |
| `byeye_tick` | --run with --runner-cmd and --live-file (row 2061 JOBS key; docstring; dry by default) | owner to confirm | owner to confirm | owner to confirm | tool `tools/byeye_tick.py`; install doc docs/byeye-tick-install.md; go-live job table |
| `ready_fix_tick` | BIFROST_READY_FIX_LIVE + --apply | owner to confirm | owner to confirm | owner to confirm | tool `tools/ready_fix_tick.py`; install doc docs/ready-fix-install.md; go-live job table |
| `build_results` | none found | owner to confirm | owner to confirm | owner to confirm | tool `tools/build_results.py`; install doc docs/build-results-install.md; go-live job table |
| `event_writers_tick` | --apply --live-file FILE | owner to confirm | owner to confirm | owner to confirm | tool `tools/event_writers_tick.py`; install doc docs/event-writers-tick-install.md; go-live job table |
| `rework_tick_run` | file rework-tick.apply | owner to confirm | owner to confirm | owner to confirm | tool `tools/rework_tick_run.py`; install doc docs/rework-tick-install.md; go-live job table |
| `rework_notify_run` | none found | owner to confirm | owner to confirm | owner to confirm | tool `tools/rework_notify_run.py`; install doc docs/rework-notify-install.md; go-live job table |
| `build_progress_tick` | none: --apply is refused (no writer named) | owner to confirm | owner to confirm | owner to confirm | tool `tools/build_progress_tick.py`; install doc docs/build-progress-install.md; go-live job table |
| `live_gates_run` | --apply (passed to each writer) | owner to confirm | owner to confirm | owner to confirm | tool `tools/live_gates_run.py`; install doc docs/live-gates-run-install.md; go-live job table |
| `builder_assign_tick_run` | file builder-assign.apply | owner to confirm | owner to confirm | owner to confirm | tool `tools/builder_assign_tick_run.py`; install doc docs/builder-assign-tick-install.md; go-live job table |
| `exit_facts_run` | --apply typed by a person (row 2315: print-cron through heartbeat.print_cron_if_asked, no literal in the source) | owner to confirm | owner to confirm | owner to confirm | tool `tools/exit_facts_run.py`; install doc docs/exit-facts-install.md; go-live job table |
| `sweep_comments` | --write typed by a person | owner to confirm | owner to confirm | owner to confirm | tool `tools/sweep_comments.py`; install doc none; go-live job table |
| `backlog_ready_tick` | --write typed by a person (row 2317: runs feed_events, board_read, ready_fix_tick in order; each hop keeps its own switch; the cron line has flock -n) | owner to confirm | owner to confirm | owner to confirm | tool `tools/backlog_ready_tick.py`; install doc docs/backlog-ready-install.md; go-live job table |
