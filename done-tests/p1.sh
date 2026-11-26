#!/usr/bin/env bash
# P1 Ledger, event store, Dum-E gateway: done list of docs/implementation-plan.md (9 tests + CI). Reader: Jarvis.
DT_NAME="P1"; . "$(dirname "$0")/lib.sh"; dt_setup "$@"
dt_test_box 1 "same event id twice -> one row, 2nd answer 'duplicate'" duplicate same_id_twice
dt_test_box 2 "same id, other content -> refused, row in 'rejected'" rejected other_content different_content
dt_test_box 3 "append with stale seq -> refused, nothing written" stale
dt_test_box 4 "writer that is not Dum-E -> refused (IR-2)" ir2 ir_2 not_dume non_dume
dt_test_box 5 "event 11 min in the future -> refused" future
dt_test_box 6 "kill during replay -> no half event" kill half_event crash
dt_test_box 7 "rebuild of 10,000 events equals the live table" rebuild
dt_test_box 8 "outbox item older than 15 min -> one alert line" outbox alert older
dt_test_box 9 "no reference to an old log version (test)" old_log legacy no_reference
hits=$(cd "$HW/engine" 2>/dev/null && grep -nE 'MIGRATED|legacy' bifrost/db.py bifrost/replay.py bifrost/roles.py bifrost/dume.py migrations/0008* 2>/dev/null | wc -l)
if ls "$HW"/engine/migrations/0008* >/dev/null 2>&1; then
  [ "$hits" = 0 ] && dt_report 9b PASS "grep MIGRATED|legacy in db, replay, roles, dume, 0008: 0 hits (Stark's P1 scope)" || dt_report 9b FAIL "grep MIGRATED|legacy in the P1 store modules: $hits hit(s)"
else dt_report 9b FAIL "no engine/migrations/0008* in the head"; fi
dt_report 10 NC "CI green on this head: read it on GitHub (gh run list -R insyncalan/bifrost-2.0 --commit ${HEAD_SHA}); this runner does not call GitHub"
dt_base_proof
dt_end
