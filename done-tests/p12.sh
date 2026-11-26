#!/usr/bin/env bash
# P12 Pre-CI and clark CI reshape: done list (7 boxes). Run on a CLARK checkout: bash done-tests/p12.sh <sha> <clark dir> [base]
# Static boxes are checked here; boxes that need GitHub runs are NOT CHECKED with the exact command. Second read by Jarvis.
DT_NAME="P12"; . "$(dirname "$0")/lib.sh"; dt_setup "$@"
cd "$HW" || exit 3
[ -f dev/tools/pre_ci.py ] && dt_report 1a PASS "dev/tools/pre_ci.py exists" || dt_report 1a FAIL "dev/tools/pre_ci.py missing"
if [ -f dev/tools/pre_ci.py ]; then
  h=$(python3 dev/tools/pre_ci.py --help 2>&1 | head -30)
  n=0; for w in ci_scan honesty scope named affected compile smoke; do echo "$h$(cat dev/tools/pre_ci.py)" | grep -qi "$w" && n=$((n+1)); done
  [ $n -ge 7 ] && dt_report 1b PASS "pre_ci.py names all six checks (ci_scan, honesty, scope, named, affected, compile, smoke)" || dt_report 1b FAIL "pre_ci.py names only $n of the checks (ci_scan, honesty, scope, named, affected, compile, smoke)"
  dt_report 1c NC "run on a fixture PR: python3 dev/tools/pre_ci.py (under loadgate.sh -p 70); needs the six results with head ${HEAD_SHA:0:8} and under 5 min: run it and paste the output"
fi
dt_test_box 2 "a line Python 3.9 cannot parse fails the compile check" compile 3_9 py39
dt_test_box 3 "fixture diffs: deleted test / added skip / fewer asserts / extra file each fail alone" honesty scope deleted_test skip assert extra_file
wf=.github/workflows/tests.yml
if [ -f $wf ]; then
  python3 - "$wf" <<'PY' && dt_report 5 PASS "tests.yml has no Tests trigger on push to main" || dt_report 5 FAIL "tests.yml still triggers Tests on push to main"
import sys,re
s=open(sys.argv[1]).read()
m=re.search(r'^on:\s*\n(.*?)(?=^\S)', s, re.S|re.M)
blk=m.group(1) if m else s
bad=re.search(r'push:\s*\n(?:\s+.*\n)*?\s+branches:\s*\[?[^\n]*\bmain\b', blk)
sys.exit(1 if bad else 0)
PY
  grep -q 'concurrency' $wf && grep -qi 'nightly' $wf && dt_report 6a PASS "tests.yml has a nightly and a concurrency group (check by eye that the nightly group never cancels)" || dt_report 6a FAIL "no nightly or no concurrency group in tests.yml"
else dt_report 5 FAIL "$wf missing"; fi
dt_report 4 NC "a PR push runs only named + affected tests: open a PR from this head, then gh run view <run> --log (run log lists the tests run)"
dt_report 6b NC "nightly not cancelled by a push and commits shard_times.txt: gh run list -R insyncalan/clark --workflow <nightly> after a push during a run"
dt_test_box 7 "a test failing twice as flaky is quarantined and a Tech Debt - Priority ticket is filed" quarantine flaky
dt_base_proof
dt_end
