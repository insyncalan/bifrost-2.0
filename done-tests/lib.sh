#!/usr/bin/env bash
# Shared helpers for the per-phase done-test runners (Jarvis, 26-11-2026).
# Usage of every runner:  bash done-tests/pN.sh <PR head sha or ref> [repo dir (default .)] [base ref (default origin/main)]
# What it does: checks the head out in a fresh detached worktree (builder code is never changed), runs the plan's
# done-list boxes, prints one line per box: PASS | FAIL | NOT CHECKED, always with the head sha.
# Exit: 0 every box PASS; 1 any FAIL; 2 no FAIL but some NOT CHECKED; 3 the runner could not start.
# A "test box" selects tests by NAME KEYWORD among the test files the PR adds or changes (never old copied tests),
# so it cannot pass on a test the builder did not write for this PR. The matched test names are printed: the reader
# checks they are the right tests. A box with no matching test is FAIL ("tests first" rule).
set -u
DT_PASS=0; DT_FAIL=0; DT_NC=0

dt_setup() {
  local ref="${1:-}" repo="${2:-.}" base="${3:-origin/main}"
  [ -n "$ref" ] || { echo "usage: $0 <head sha or ref> [repo dir] [base ref]"; exit 3; }
  REPO=$(git -C "$repo" rev-parse --show-toplevel 2>/dev/null) || { echo "NOT CHECKED: $repo is not a git repo"; exit 3; }
  HEAD_SHA=$(git -C "$REPO" rev-parse --verify -q "$ref^{commit}") || { echo "NOT CHECKED: $ref is not a commit in $REPO (git fetch origin pull/<N>/head first)"; exit 3; }
  BASE_SHA=$(git -C "$REPO" merge-base "$base" "$HEAD_SHA" 2>/dev/null) || { echo "NOT CHECKED: no merge-base of $base and $HEAD_SHA"; exit 3; }
  WT=$(mktemp -d "${TMPDIR:-/tmp}/dt-XXXXXX") || exit 3
  git -C "$REPO" worktree add -q --detach "$WT/head" "$HEAD_SHA" || exit 3
  trap dt_cleanup EXIT
  HW="$WT/head"
  NEW_TESTS=$(git -C "$REPO" diff --name-only --diff-filter=AM "$BASE_SHA" "$HEAD_SHA" | grep -E '(^|/)test_[^/]*\.py$' || true)
  echo "== $DT_NAME | head $HEAD_SHA | base $BASE_SHA | $(TZ=Asia/Dubai date '+%d-%m %H:%M') Dubai =="
  echo "test files added or changed by the PR: $(echo "$NEW_TESTS" | grep -c . )"
}

dt_cleanup() { git -C "$REPO" worktree remove --force "$WT/head" >/dev/null 2>&1; git -C "$REPO" worktree remove --force "$WT/base" >/dev/null 2>&1; rm -rf "$WT"; }

dt_report() {  # n status text
  echo "BOX $1 $2 [head ${HEAD_SHA:0:8}] $3"
  case "$2" in PASS) DT_PASS=$((DT_PASS+1));; FAIL) DT_FAIL=$((DT_FAIL+1));; *) DT_NC=$((DT_NC+1));; esac
}

dt_stub_path() { local s="$WT/stub"; mkdir -p "$s"; printf '#!/bin/sh\necho "osascript $*" >> "%s/calls"\nexit 1\n' "$s" > "$s/osascript"; chmod +x "$s/osascript"; echo "$s"; }

# run unittest on the PR's own test files whose name or test ids match any keyword; $1 box, $2 text, rest = keywords
dt_test_box() {
  local n="$1" text="$2"; shift 2
  [ -n "$NEW_TESTS" ] || { dt_report "$n" FAIL "$text: the PR adds no test file (tests first)"; return; }
  local k kw="" mods="" f ov; eval "ov=\${DT_KW_$n:-}"   # DT_KW_<box>="a,b" replaces the default keywords for that box
  [ -n "$ov" ] && { IFS=, read -r -a _ovk <<<"$ov"; set -- "${_ovk[@]}"; }
  for k in "$@"; do kw="$kw -k $k"; done
  for f in $NEW_TESTS; do mods="$mods $f"; done
  local out rc ran
  out=$(cd "$HW" && PATH="$(dt_stub_path):$PATH" PYTHONDONTWRITEBYTECODE=1 python3 - $kw -- $mods 2>&1 <<'PY'
import sys, unittest, importlib.util, os
args = sys.argv[1:]
kws = [args[i+1] for i, a in enumerate(args) if a == "-k"]
files = args[args.index("--")+1:]
suite = unittest.TestSuite(); loader = unittest.defaultTestLoader
for f in files:
    d = os.path.dirname(os.path.abspath(f)); root = os.path.abspath(f)
    p = root
    while p != "/" and not os.path.isdir(os.path.join(p, "bifrost")) : p = os.path.dirname(p)
    for extra in (d, os.path.join(p, "engine") if p != "/" else d, p):
        if extra not in sys.path: sys.path.insert(0, extra)
    name = os.path.splitext(os.path.basename(f))[0]
    spec = importlib.util.spec_from_file_location(name, f); m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m; spec.loader.exec_module(m)
    suite.addTests(loader.loadTestsFromModule(m))
def flat(s):
    for t in s:
        if isinstance(t, unittest.TestSuite): yield from flat(t)
        else: yield t
picked = [t for t in flat(suite) if any(k.lower() in t.id().lower() for k in kws)]
print("MATCHED %d tests:" % len(picked))
for t in picked: print("  " + t.id())
r = unittest.TextTestRunner(verbosity=0, stream=sys.stdout).run(unittest.TestSuite(picked))
sys.exit(0 if picked and r.wasSuccessful() else 1)
PY
  ); rc=$?
  ran=$(echo "$out" | sed -n 's/^MATCHED \([0-9]*\) tests.*/\1/p' | head -1)
  if [ "${ran:-0}" = 0 ]; then dt_report "$n" FAIL "$text: no test of this PR matches [$*] (or the file did not load): $(echo "$out" | tail -2 | tr '\n' ' ' | cut -c1-200)"
  elif [ $rc -eq 0 ]; then dt_report "$n" PASS "$text: $ran test(s) ran OK: $(echo "$out" | sed -n '2,4p' | tr -s ' \n' ' ' | cut -c1-240)"
  else dt_report "$n" FAIL "$text: $ran matched, run failed: $(echo "$out" | grep -E 'FAIL|ERROR|Error' | head -3 | tr '\n' ' ' | cut -c1-240)"; fi
}

# tests-first proof: the PR's test files copied onto the base must FAIL there
dt_base_proof() {
  [ -n "$NEW_TESTS" ] || { dt_report B0 NC "tests-first proof: no new test files"; return; }
  git -C "$REPO" worktree add -q --detach "$WT/base" "$BASE_SHA" || { dt_report B0 NC "tests-first proof: base checkout failed"; return; }
  local f rc=0 out
  for f in $NEW_TESTS; do mkdir -p "$WT/base/$(dirname "$f")"; cp "$HW/$f" "$WT/base/$f"; done
  out=$(cd "$WT/base" && for f in $NEW_TESTS; do d=$(dirname "$f"); (cd "$d" && PYTHONPATH="$WT/base/engine:$WT/base/engine/tests:." PYTHONDONTWRITEBYTECODE=1 python3 -m unittest "$(basename "${f%.py}")" 2>&1 | tail -1); done)
  if echo "$out" | grep -q '^OK'; then dt_report B0 FAIL "tests-first proof: some new test files also pass on the base (they prove nothing): $(echo "$out" | sort | uniq -c | tr '\n' ' ')"
  else dt_report B0 PASS "tests-first proof: new tests fail on the base $BASE_SHA ($(echo "$out" | grep -c FAILED) file(s) FAILED)"; fi
}

dt_end() {
  echo "SUMMARY $DT_NAME head ${HEAD_SHA:0:8}: PASS $DT_PASS, FAIL $DT_FAIL, NOT CHECKED $DT_NC"
  [ $DT_FAIL -gt 0 ] && exit 1; [ $DT_NC -gt 0 ] && exit 2; exit 0
}
