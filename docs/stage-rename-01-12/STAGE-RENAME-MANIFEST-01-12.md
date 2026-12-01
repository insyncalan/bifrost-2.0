# Stage rename manifest (Wanda, 01-12-2026 12:2x; from a Haiku search + Sonnet classification; counts from grep, files not opened line by line)

Canonical (engine rules/transitions.json, feed B2_STAGES): 0 Backlog, 1 Ready for Build, 2 Build, 3 QA, 4 Ready to Merge (Rework = sub_state), 5 Merged, 6 Released. KV ledger still stores legacy numbers (Merged 7, Released 8). Board Status field keeps old names until Bifrost runs on clark (Alan 28-11).

| Class | Place | Change | Owner |
|---|---|---|---|
| A labels only | tower web livedata.py, livedata_new.py (PHASES), board_sync.py (NAMES); bifrost_feed.py old STAGES (lines 40, 310) | rename text, keep numbers | Jarvis (tower), Hawkeye reads |
| A/B | comms/_tools: control_centre_refresh.py:733, board_poller.py:262-269, refresh_dash106.py | labels only; numbers are data keys | Wanda |
| A/B | S.H.I.E.L.D scripts and mirrors: ledger/ledger.py:4, tower-core/wo.py:49 (value compare, B), tower-jobs/livedata.py:10, friday/board_sync.py (+test), tower-web/board_sync.py | labels; wo.py:49 with the board rename | Wanda |
| A/B | Sidecar readers.rs:639 STAGE_NAMES[9] (+tests) | labels only; index is the legacy number; guarded Tauri code | Wanda |
| B | bifrost_feed.py (32), bifrost-main-0210 kv_ledger.py:25, gh_state_writer.py, read_record.py, ledger_guard stage7_check, live_kv/*, intake_check.py:19, www/bifrost/bifrost.js (stage===7, S7ORDER) | WORDING ONLY now; numbers wait for the number migration | Jarvis + Hawkeye |
| B data | release.json, train.new.json, state.json | regenerate, never hand edit | Jarvis |
| C legacy on purpose | bifrost-2.0 seed_stage.py, intake_check.py, test_w9_3c_seed_stage.py, test_kv_seed_stage.py, test_w9_4c_issue_intake.py, test_w7_stage_names.py, migrations 0007/0008 | add comment 'old board names, read on purpose'; no rename | Hawkeye |
| D docs/rules in use | S.H.I.E.L.D status/board/stages.md (DONE 12:2x), ticket-to-release-playbook.md (40), quality-gates-and-review.md, roster cards (wanda stark jarvis friday), agents-policy-and-retro-rules.md, agent-use-rules, ledger/README, access/README, anthropic-development-principles.md; bifrost-2.0 docs; GOALS.md live 'how to read stages' text | rename text; shield-lib is a read-only mirror refreshed by the sync | Wanda |
| E leave | tower logs (1877), S.H.I.E.L.D learning/ (7283, third party), fixtures, dated records | none | none |
| F not a stage | loadgate.sh, parker-setup.sh, merge_main.sh etc. (~30) | none | none |

Phase 2 (design first, own G11 row): KV stage NUMBER migration 7/8 -> 5/6, readers.rs index, bifrost.js, ledger_guard stage7_check, wo.py:49. Not a rename: breaks merge gating if done blind.
NOT CHECKED: www/bifrost/bifrost.js lines, ~/wo/RULES.md (tower and Mac), sidecar tests, tower data files.
