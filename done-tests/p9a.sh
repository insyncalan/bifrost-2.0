#!/usr/bin/env bash
# P9a Dum-E collector core: done list (3 boxes). Reader/tester: Cap; second read optional by Jarvis.
DT_NAME="P9a"; . "$(dirname "$0")/lib.sh"; dt_setup "$@"
dt_test_box 1 "recorded GitHub fixture stream replayed twice -> identical ledger" replay_twice replayed_twice identical fixture_stream
dt_test_box 2 "a revert PR is linked to its row" revert
dt_test_box 3 "a force-push gives HEAD_CHANGED" force_push forcepush head_changed
dt_report 4 NC "live collector against GitHub is out of this phase's done list (fixtures only until wiring after P2)"
dt_base_proof
dt_end
