#!/usr/bin/env bash
# P0 Repo, Bifrost CI, pinned Node: done list of docs/implementation-plan.md (4 boxes). Second read by Jarvis.
DT_NAME="P0"; . "$(dirname "$0")/lib.sh"; dt_setup "$@"
cd "$HW" || exit 3
want=""; [ -f .nvmrc ] && want=$(tr -d 'v \n' < .nvmrc)
have=$(node --version 2>/dev/null | tr -d 'v')
if [ -n "$want" ] && [ "$have" = "$want" ]; then
  (cd engine/xstate && npm ci --ignore-scripts --no-audit --no-fund >/dev/null 2>&1); ci=$?
  if [ $ci -ne 0 ]; then dt_report 1 NC "npm ci failed (exit $ci): the suite was not run"; dt_report 2 NC "needs npm ci"; dt_report 3 NC "needs npm ci"
  else
    out=$(cd engine && PATH="$(dt_stub_path):$PATH" python3 run_tests.py 2>&1); rc=$?
    last=$(echo "$out" | grep -E '^(Ran|OK|FAILED)' | tr '\n' ' ')
    [ $rc -eq 0 ] && dt_report 1 PASS "run_tests.py exit 0: $last" || dt_report 1 FAIL "run_tests.py exit $rc: $last"
    s=$(bash engine/smoke.sh 2>&1 | tail -3); echo "$s" | grep -q 'SMOKE OK' && dt_report 2 PASS "smoke.sh prints SMOKE OK" || dt_report 2 FAIL "smoke.sh: $(echo "$s" | tr '\n' ' ' | cut -c1-200)"
    bad=$(echo "$out" | grep -E '^(FAIL|ERROR):' | wc -l)
    [ "$bad" = 0 ] && dt_report 3 PASS "no FAIL/ERROR line in the run (the 9 macOS-only cases pass or are skipped; skip reasons: $(echo "$out" | grep -ci 'skipped.*darwin\|skip.*macos') line(s) name darwin/macOS)" || dt_report 3 FAIL "$bad FAIL/ERROR line(s) in the run"
  fi
else
  dt_report 1 NC "Node here is '${have:-none}', the head pins '${want:-nothing (no .nvmrc)}': the suite is not run on another Node (decide.mjs refuses it)"; dt_report 2 NC "same reason"; dt_report 3 NC "same reason"
fi
[ -f .nvmrc ] && grep -q '"node"' engine/xstate/package.json package.json 2>/dev/null && dt_report 4a PASS ".nvmrc = '$want' and package.json engines.node present" || dt_report 4a FAIL ".nvmrc or package.json engines.node missing"
dt_report 4b NC "node --version on the Mac, each lead box and in CI: run on each box: node --version (must print v${want:-<pinned>}); record each output"
dt_report 4c NC "Bifrost CI job: gh run list -R insyncalan/bifrost-2.0 --commit ${HEAD_SHA}; needs Ubuntu run with run_tests.py exit 0 on this sha"
dt_end
