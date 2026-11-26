#!/usr/bin/env bash
# P4 Ready check lint: done list (3 boxes). Reader/tester: Cap; second read optional by Jarvis.
DT_NAME="P4"; . "$(dirname "$0")/lib.sh"; dt_setup "$@"
dt_test_box 1 "15 fixture bodies (pass + each single failure) give the same result twice" deterministic fixtures_15 fifteen same_result
dt_test_box 2 "hash changes only when the five-item section changes" hash
dt_test_box 3 "body edit in stage 1 -> state 0 (Backlog)" body_edit body_changed stage1 stage_1
n=$(ls "$HW"/engine/tests/fixtures/*lint* "$HW"/engine/tests/fixtures/ready* "$HW"/rules/*lint* 2>/dev/null | wc -l)
[ "$n" -ge 15 ] && dt_report 1b PASS "$n fixture file(s) with lint/ready in the name (plan wants 15 bodies; the reader counts them)" || dt_report 1b NC "found $n lint fixture file(s) by name; the 15 bodies may sit in one file: count by hand"
dt_base_proof
dt_end
