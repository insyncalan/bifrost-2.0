# Bifrost 2.0 owner-switch table (G11, row 2059)

This table is the go record for the jobs whose owner `docs/bifrost-go-live.md` still lists as unnamed. The switch is set by the named owner, never by the builder of the job.

Rule for the owner and go cells: a name or a quote is written here only when a file or a comment quotes it (the go as `Alan DD-MM HH:MM "words"`, relayed by Jarvis). No such quote was found for any row on the build day (03-12), so every cell below still reads pending. A later row fills a cell when Jarvis relays Alan's go; nothing here flips a switch.

Roster for the owner cell: Jarvis, Wanda, Parker.

| job | switch | owner | Alan's go |
|---|---|---|---|
| `feed_events` | BIFROST_FEED_INTAKE_LIVE=1 with --kv --apply | owner to confirm | owner to confirm |
| `ledger_recompute_daily` | none (read-only) | owner to confirm | owner to confirm |
| `rework_tick` | --apply (see install doc) | owner to confirm | owner to confirm |
| `qa_tick` | --apply (see install doc) | owner to confirm | owner to confirm |
| `read_tick` | --apply (the flag in the tool docstring; no install doc yet) | owner to confirm | owner to confirm |
| `reentry_tick` | --apply (row 2061; docstring: one compare-and-set write per stopped ticket; dry by default; no install doc yet) | owner to confirm | owner to confirm |
| `byeye_tick` | --run with --runner-cmd and --live-file (row 2061 JOBS key; docstring; dry by default) | owner to confirm | owner to confirm |
| `ready_fix_tick` | BIFROST_READY_FIX_LIVE + --apply | owner to confirm | owner to confirm |
| `build_results` | none found | owner to confirm | owner to confirm |
| `event_writers_tick` | --apply --live-file FILE | owner to confirm | owner to confirm |
| `rework_tick_run` | file rework-tick.apply | owner to confirm | owner to confirm |
| `rework_notify_run` | none found | owner to confirm | owner to confirm |
| `build_progress_tick` | none: --apply is refused (no writer named) | owner to confirm | owner to confirm |
| `live_gates_run` | --apply (passed to each writer) | owner to confirm | owner to confirm |
