#!/usr/bin/env bash
# QA on the QA Server, ONE command (W5-5).
#   qa_run.sh <pr-number>                          fresh clone of the PR head, QA checks, one verdict line
#   qa_run.sh --repo DIR --head SHA --base SHA [--ref REF]   the same on a clone you already have (fixtures); REF = digits (a PR), row-<digits> (a branch-only row) or local (default): names the output folder FACTS/REF-head8, the named file and the junit root (row 2290)
#   qa_run.sh --clark <pr> | --clark --repo DIR --head SHA --base SHA   CLARK mode (also automatic when the base has dev/run_tests.py and no engine/tests): see the clark block below
# Checks (each alone, never from the PR's own copy of the checker: the script is taken from the BASE):
#   test_honesty  tools/honesty_check.py at the base (HONESTY=path overrides), exit 0 pass, 1 fail, 2 not checked
#   named tests   the changed engine/tests/test_*.py modules, one at a time (unittest discover, the clean base layout) through the QA Server's loadgate.sh -p 70
# ci: PR runs read the Actions jobs of the head (ci_runs.json, ci.txt): fail = QA_FAILED ci, not finished = NOT_CHECKED ci. scope (needs a ticket spec), the read and by-eye are not run here: printed as NOT RUN, never as a pass.
# Output: one line  QA <ref> <head8> PASS|QA_FAILED|NOT_CHECKED <failing checks>   exit 0 / 1 / 2; the result lines go to $FACTS.
set -u
REPO_SLUG=${BIFROST_REPO:-insyncalan/bifrost-2.0}
RUNS=${QA_RUNS:-/home/creaite/bifrost2/qa-runs}
FACTS=${FACTS:-$RUNS/facts}
PR="" DIR="" HEAD="" BASE="" CLARK=0 REFARG="" HAVEREF=0
while [ $# -gt 0 ]; do case "$1" in
  --ref) [ $# -ge 2 ] || { echo "REFUSED: --ref needs a value (NOT CHECKED, nothing run)"; exit 2; }; REFARG=$2; HAVEREF=1; shift 2;;
  --clark) CLARK=1; shift;; --repo) DIR=$2; shift 2;; --head) HEAD=$2; shift 2;; --base) BASE=$2; shift 2;;
  [0123456789]*) case "$1" in *[!0123456789]*) echo "usage: qa_run.sh <pr> | --repo DIR --head SHA --base SHA" >&2; exit 2;; esac; PR=$1; shift;; *) echo "usage: qa_run.sh <pr> | --repo DIR --head SHA --base SHA" >&2; exit 2;; esac; done
# row 2290: --ref is for --repo runs only and must be digits, row-<digits> or local (the same set qa_junit.py and tools/build_results.py read); checked before any work
if [ "$HAVEREF" = 1 ]; then
  [ -z "$PR" ] || { echo "REFUSED: --ref is for --repo runs, not a PR number (NOT CHECKED, nothing run)"; exit 2; }
  [[ "$REFARG" =~ ^([0-9]+|row-[0-9]+|local)$ ]] && [ ${#REFARG} -le 40 ] || { echo "REFUSED: bad --ref (digits, row-<digits> or local, up to 40 characters; NOT CHECKED, nothing run)"; exit 2; }
fi
[ "$CLARK" = 1 ] && REPO_SLUG=${CLARK_REPO:-insyncalan/clark}
if [ -n "$PR" ]; then
  DIR=$RUNS/pr-$PR; rm -rf "$DIR"; mkdir -p "$RUNS"
  gh repo clone "$REPO_SLUG" "$DIR" -- -q >/dev/null 2>&1 || { echo "QA $PR NOT_CHECKED clone failed"; exit 2; }
  ( cd "$DIR" && gh pr checkout "$PR" >/dev/null 2>&1 ) || { echo "QA $PR NOT_CHECKED pr checkout failed"; exit 2; }
  HEAD=$(git -C "$DIR" rev-parse HEAD); BASE=$(git -C "$DIR" rev-parse origin/main); REF=$PR
else
  [ -n "$DIR" ] && [ -n "$HEAD" ] && [ -n "$BASE" ] || { echo "usage: qa_run.sh <pr> | --repo DIR --head SHA --base SHA" >&2; exit 2; }
  HEAD=$(git -C "$DIR" rev-parse "$HEAD") && BASE=$(git -C "$DIR" rev-parse "$BASE") || { echo "QA local NOT_CHECKED bad sha"; exit 2; }
  REF=${REFARG:-local}
fi
H8=${HEAD:0:8}; mkdir -p "$FACTS"; OUT=$FACTS/$REF-$H8; rm -rf -- "$OUT"; if [ -e "$OUT" ] || [ -L "$OUT" ]; then echo "REFUSED: output folder $OUT could not be emptied"; exit 2; fi; mkdir -p "$OUT"      # row 2052: every run starts with an empty output folder
# row 2181: every diff is against the MERGE-BASE (a test main added after the PR branched is not the PR's change) with core.quotePath=false (a non-ASCII name stays whole); no merge-base = NOT_CHECKED
MB=$(git -C "$DIR" merge-base "$BASE" "$HEAD" 2>/dev/null) || { echo "QA $REF $H8 NOT_CHECKED no merge-base of the base and the head"; exit 2; }
gdiff() { git -c core.quotePath=false -C "$DIR" diff "$@"; }
# row 2181: a changed test file whose name has whitespace, a glob character, # ; or & (row 2421 AP5) cannot be passed to the runners safely (read loops, unittest -p): NOT_CHECKED rc 2 naming the file, before any run, no verdict on the PR
while IFS= read -r -d '' UF; do
  UB=${UF##*/}
  case $UB in test_*.py) case $UB in *[[:space:]]*|*"*"*|*"?"*|*"["*|*"]"*|*"\\"*|*"#"*|*";"*|*"&"*)
    UB=${UB//$'\t'/\\t}; UB=${UB//$'\n'/\\n}; echo "QA $REF $H8 NOT_CHECKED unsafe test file name: $UB"; exit 2;; esac;; esac
done < <(gdiff -z --name-only "$MB" "$HEAD" 2>/dev/null)
# Row 2038 (BIF-01): PR code never runs with this script's env or the box's gh login. PR_ENV = env -i + the names of QA_ENV_KEEP (the same list as PR_ENV_KEEP in tools/pre_ci.py) + a scratch HOME (no ~/.config/gh); no token name is kept.
# The gh reads of this script (clone, checkout, Actions API) run in its own env, outside every PR code step, and nothing they return is passed into one. The load gate runs in the script's env; the PR code behind it runs under PR_ENV.
QA_ENV_KEEP="PATH LANG LC_ALL TZ BIFROST_TRANSITIONS"
SAFE_HOME=$OUT/pr-home; mkdir -p "$SAFE_HOME"
PR_ENV=(env -i HOME="$SAFE_HOME")
for n in $QA_ENV_KEEP; do [ -n "${!n+x}" ] && PR_ENV+=("$n=${!n}"); done
# row 2052: the PATH of PR code is fixed system directories (same as PR_PATH in tools/pre_ci.py), not this script's PATH; the name stays in QA_ENV_KEEP, the value is replaced
PR_PATH_VALUE="/usr/local/bin:/usr/bin:/bin"
NODE_BIN=$(command -v node 2>/dev/null || true)      # node must stay findable: add only its own folder
# row 2052 (rule a): that folder joins the PATH only if root owns it, no group or world can write it and it is not under HOME; else it is left out
if [ -n "$NODE_BIN" ]; then
  NODE_DIR=$(readlink -f "$(dirname "$(readlink -f "$NODE_BIN")")")
  read -r NODE_UID NODE_MODE < <(stat -c '%u %a' "$NODE_DIR" 2>/dev/null) || NODE_UID=x
  NODE_OK=0; [ "$NODE_UID" = 0 ] && [[ "$NODE_MODE" =~ ^[0-7]+$ ]] && [ $(( 8#$NODE_MODE & 8#22 )) -eq 0 ] && NODE_OK=1
  for NODE_H in "${HOME:-}" "$(readlink -f "${HOME:-/nonexistent}")"; do [ -n "$NODE_H" ] && case "$NODE_DIR" in "$NODE_H"|"${NODE_H%/}"/*) NODE_OK=0;; esac; done
  [ "$NODE_OK" = 1 ] && case ":$PR_PATH_VALUE:" in *":$NODE_DIR:"*) ;; *) PR_PATH_VALUE="$PR_PATH_VALUE:$NODE_DIR";; esac
fi
PR_ENV+=("PATH=$PR_PATH_VALUE")
# CLARK mode (WP2): clark keeps its tests in tests/ and runs them with dev/run_tests.py. On when --clark is given or the BASE has dev/run_tests.py and no engine/tests.
# Checks, all read-only on GitHub: changed tests/test_*.py one at a time under the load gate (-p 80, --with-quarantined so a quarantined file is not skipped);
# dev/tools/core_select.py --check (head tree); dev/tools/ci_scan.py of the BASE (a PR cannot edit its own checker) over BASE..HEAD; git merge-tree --write-tree of main and the head;
# the newest "Tests" Actions run of the exact head (PR runs; QA_GH overrides gh for fixtures). A deleted test file = QA_FAILED. A step that cannot run = NOT_CHECKED, never a pass.
if [ "$CLARK" = 0 ] && git -C "$DIR" cat-file -e "$BASE:dev/run_tests.py" 2>/dev/null && ! git -C "$DIR" ls-tree -d --name-only "$BASE" engine/tests 2>/dev/null | grep -q .; then CLARK=1; fi
if [ "$CLARK" = 1 ]; then
  GATE=${QA_LOADGATE:-$(cd "$(dirname "$0")" && pwd)/loadgate.sh}; GH=${QA_GH:-gh}
  # P0 (Wanda WO-M74440): the clark Chrome tests find their browser by CLARK_CHROME, which env -i dropped. Clark mode only (the bifrost allowlist stays 5 names): a path that is an executable regular file is passed, nothing else.
  # Row 2418 AP3: the value must be ONE line, an ABSOLUTE path, an existing executable regular file; any other value (set but invalid) is not passed and is said (CHROMEW: the verdict line and $OUT/clark_chrome.txt). Unset says nothing.
  CHROMEW=""
  if [ -n "${CLARK_CHROME:-}" ]; then
    case $CLARK_CHROME in
      *$'\n'*|*$'\r'*) CHROMEW="CLARK_CHROME not used: more than one line";;
      /*) if [ -f "$CLARK_CHROME" ] && [ -x "$CLARK_CHROME" ]; then PR_ENV+=("CLARK_CHROME=$CLARK_CHROME"); else CHROMEW="CLARK_CHROME not used: not an executable file"; fi;;
      *) CHROMEW="CLARK_CHROME not used: not an absolute path";;
    esac
    [ -z "$CHROMEW" ] || echo "$CHROMEW" > "$OUT/clark_chrome.txt"
  fi
  FAILED=() NOTCHK=()
  CMODS=$(gdiff -M --name-only --diff-filter=AM "$MB" "$HEAD" 2>/dev/null | grep -E '^tests/test_[^/]*\.py$')
  CDEL=$(gdiff -M --name-only --diff-filter=D "$MB" "$HEAD" 2>/dev/null | grep -E '^tests/test_[^/]*\.py$')
  OTHER=$(gdiff --name-only "$MB" "$HEAD" 2>/dev/null | grep -E '(^|/)test_[^/]*\.py$' | grep -Ev '^tests/test_[^/]*\.py$' | head -1)
  # Row 2419 (P0): a MERGED PR is part of main, so its diff against origin/main is empty. Only then (a PR number, all three lists empty, state MERGED read with gh in this script's own env, outside every PR step) the changed tests are
  # the test files of the PR's own file list (GitHub: status + path), used only when that list's head is the checked-out HEAD. A PR that is not merged, or whose state could not be read, keeps today's answer below; a list that could
  # not be read, or is for another head, is NOT_CHECKED naming why (both heads). removed = deleted; added, modified, changed, renamed (new path) = changed.
  if [ -z "$CMODS" ] && [ -z "$CDEL" ] && [ -z "$OTHER" ] && [ -n "$PR" ] && [ "$("$GH" pr view "$PR" --repo "$REPO_SLUG" --json state -q .state 2>/dev/null)" = MERGED ]; then
    PHEAD=$("$GH" api "repos/$REPO_SLUG/pulls/$PR" --jq .head.sha 2>/dev/null) || PHEAD=""
    PFILES=$("$GH" api "repos/$REPO_SLUG/pulls/$PR/files" --paginate --jq '.[]|"\(.status)\t\(.filename)"' 2>/dev/null); PFRC=$?
    if [ -z "$PHEAD" ] || [ "$PFRC" -ne 0 ]; then echo "QA $REF $H8 NOT_CHECKED no changed tests (merged PR: its file list or head could not be read from GitHub)"; exit 2; fi
    if [ "$PHEAD" != "$HEAD" ]; then echo "QA $REF $H8 NOT_CHECKED no changed tests (merged PR: GitHub's head ${PHEAD:0:8} is not the checked-out head $H8)"; exit 2; fi
    CMODS=$(printf '%s\n' "$PFILES" | awk -F'\t' '$1!="removed"{print $2}' | grep -E '^tests/test_[^/]*\.py$')
    CDEL=$(printf '%s\n' "$PFILES" | awk -F'\t' '$1=="removed"{print $2}' | grep -E '^tests/test_[^/]*\.py$')
    OTHER=$(printf '%s\n' "$PFILES" | cut -f2 | grep -E '(^|/)test_[^/]*\.py$' | grep -Ev '^tests/test_[^/]*\.py$' | head -1)
  fi
  if [ -z "$CMODS" ] && [ -z "$CDEL" ] && [ -z "$OTHER" ]; then echo "QA $REF $H8 NOT_CHECKED no changed tests (nothing to run: a change with no test is not QA-passed)"; exit 2; fi
  [ -n "$OTHER" ] && NOTCHK+=("tests outside tests/: $OTHER")
  while IFS= read -r d <&3; do [ -n "$d" ] && FAILED+=("test_deleted:${d#tests/}"); done 3<<< "$CDEL"
  git -C "$DIR" checkout -q "$HEAD" 2>/dev/null || NOTCHK+=(checkout)
  while IFS= read -r f <&3; do
    [ -n "$f" ] || continue
    m=${f#tests/}
    ( cd "$DIR" && bash "$GATE" -p 80 "${PR_ENV[@]}" python3 dev/run_tests.py --with-quarantined "$m" ) > "$OUT/$m.log" 2>&1; rc=$?
    if [ $rc -eq 75 ]; then NOTCHK+=("tests:$m"); elif [ $rc -ne 0 ]; then FAILED+=("tests:$m"); fi
  done 3<<< "$CMODS"
  ( cd "$DIR" && bash "$GATE" -p 80 "${PR_ENV[@]}" python3 dev/tools/core_select.py --check ) > "$OUT/core_select.log" 2>&1; rc=$?
  case $rc in 0) ;; 75) NOTCHK+=(core_select);; 1) FAILED+=(core_select);; *) NOTCHK+=(core_select);; esac
  BW=$OUT/base-tree; rm -rf "$BW"; git -C "$DIR" worktree prune
  if git -C "$DIR" cat-file -e "$BASE:dev/tools/ci_scan.py" 2>/dev/null && git -C "$DIR" worktree add -q --detach "$BW" "$BASE" >/dev/null 2>&1; then
    python3 "$BW/dev/tools/ci_scan.py" --repo "$DIR" --base "$BASE" --head "$HEAD" > "$OUT/ci_scan.log" 2>&1; rc=$?
    case $rc in 0) ;; 1) FAILED+=(ci_scan);; *) NOTCHK+=(ci_scan);; esac
  else NOTCHK+=(ci_scan); fi
  MAINREF=origin/main; git -C "$DIR" rev-parse -q --verify "$MAINREF" >/dev/null || MAINREF=$BASE
  git -C "$DIR" merge-tree --write-tree "$MAINREF" "$HEAD" > "$OUT/merge_tree.log" 2>&1; rc=$?
  case $rc in 0) ;; 1) FAILED+=(merge_conflict);; *) NOTCHK+=(merge_tree);; esac
  CI=none
  if [ -n "$PR" ] || [ -n "${QA_GH:-}" ]; then
    RUN=$("$GH" api "repos/$REPO_SLUG/actions/runs?head_sha=$HEAD" --jq '[.workflow_runs[]|select(.name=="Tests" and .head_sha=="'"$HEAD"'")][0]|if . then "\(.status) \(.conclusion)" else "none" end' 2>"$OUT/ci.err")
    case "$RUN" in
      "completed success") CI=pass;; "completed failure"|"completed timed_out") CI=fail;; *) CI=not_checked;; esac
    echo "$RUN" > "$OUT/ci_runs.txt"; echo "$CI" > "$OUT/ci.txt"
    case $CI in fail) FAILED+=(ci);; not_checked) NOTCHK+=(ci);; esac
  fi
  if [ ${#FAILED[@]} -gt 0 ]; then V=QA_FAILED; X=1; WHAT=${FAILED[*]}
  elif [ ${#NOTCHK[@]} -gt 0 ]; then V=NOT_CHECKED; X=2; WHAT=${NOTCHK[*]}
  else V=PASS; X=0; if [ "$CI" = pass ]; then CIW="ci pass"; else CIW="CI not run (local)"; fi; LIST=$(printf '%s\n' "${CMODS//tests\//}" | paste -sd, - | sed 's/,/, /g'); WHAT="clark; tests: ${LIST:-none} ok; core_select ok; ci_scan ok; merge clean; $CIW; scope/read/by-eye NOT RUN here"; fi
  [ -z "$CHROMEW" ] || WHAT="$WHAT; $CHROMEW"
  echo "QA $REF $H8 $V $WHAT" | tee "$OUT/verdict.txt"
  exit $X
fi
# This script and honesty_check.py read engine/tests only. A test file changed anywhere else (clark keeps its tests in tests/) is not read: NOT_CHECKED, never "none changed" and a PASS.
OUTSIDE=$(gdiff --name-only "$MB" "$HEAD" 2>/dev/null | grep -E '(^|/)test_[^/]*\.py$' | grep -v '^engine/tests/' | head -1)
if [ -n "$OUTSIDE" ]; then echo "QA $REF $H8 NOT_CHECKED tests changed outside engine/tests (not this repo's layout): $OUTSIDE"; exit 2; fi
# A head that changes no engine test file at all (an added, changed or deleted test_*.py) gives the QA nothing to run: NOT_CHECKED, never "tests: none changed ok" and a PASS.
if [ -z "$(gdiff --name-only "$MB" "$HEAD" -- 'engine/tests/test_*.py' 2>/dev/null | head -1)" ]; then echo "QA $REF $H8 NOT_CHECKED no changed tests (nothing to run: a change with no test is not QA-passed)"; exit 2; fi
TOOL=${HONESTY:-$OUT/honesty_check.py}
if [ -z "${HONESTY:-}" ]; then git -C "$DIR" show "$BASE:tools/honesty_check.py" > "$TOOL" 2>/dev/null || { echo "QA $REF $H8 NOT_CHECKED no tools/honesty_check.py at the base (W5-6 not on main: set HONESTY=path)"; exit 2; }; fi
GATE=${QA_LOADGATE:-$(cd "$(dirname "$0")" && pwd)/loadgate.sh}
FAILED=() NOTCHK=()
python3 -I "$TOOL" --repo "$DIR" --base "$BASE" --head "$HEAD" --json > "$OUT/test_honesty.json" 2>"$OUT/test_honesty.err"; c=$?
case $c in 0) ;; 1) FAILED+=(test_honesty);; *) NOTCHK+=(test_honesty);; esac
MODS=$(gdiff --name-only --diff-filter=AM "$MB" "$HEAD" -- 'engine/tests/test_*.py' | sed 's#engine/tests/##; s#\.py$##')
git -C "$DIR" checkout -q "$HEAD" 2>/dev/null
if [ -f "$DIR/engine/xstate/package-lock.json" ] && [ ! -d "$DIR/engine/xstate/node_modules" ]; then
  # row 2038: node_modules come from the BASE lockfile and package.json (a PR that changes package-lock.json cannot change what the tests import); no base lockfile = NOT_CHECKED npm_ci, npm is not called
  NX=$OUT/base-xstate; rm -rf "$NX"; mkdir -p "$NX"
  if git -C "$DIR" show "$BASE:engine/xstate/package-lock.json" > "$NX/package-lock.json" 2>/dev/null && git -C "$DIR" show "$BASE:engine/xstate/package.json" > "$NX/package.json" 2>/dev/null \
     && ( cd "$NX" && npm ci --ignore-scripts --no-audit --no-fund ) > "$OUT/npm.log" 2>&1 && mv "$NX/node_modules" "$DIR/engine/xstate/node_modules"; then :; else NOTCHK+=(npm_ci); fi
fi
while IFS= read -r m <&3; do
  [ -n "$m" ] || continue
  ( cd "$DIR/engine" && bash "$GATE" -p 70 "${PR_ENV[@]}" PYTHONPATH=. python3 -m unittest discover -s tests -t tests -p "$m.py" ) > "$OUT/$m.log" 2>&1; rc=$?
  if [ $rc -eq 75 ]; then NOTCHK+=("tests:$m"); elif [ $rc -ne 0 ]; then FAILED+=("tests:$m"); fi      # 75 = the load gate did not start it (over the gate): not checked, never a pass and never a test failure
done 3<<< "$MODS"
# pre-CI (W5-7): tools/pre_ci.py of the BASE (a PR cannot edit its own checker; PRE_CI_FROM=<dir holding tools/pre_ci.py> overrides): six steps, one JSON line, FAIL <step> lines last.
# facts: head, base_sha and the ticket's named tests ("tests/<file>.py::<name>", one per line in $QA_NAMED, default $RUNS/named/<ref>.txt). Exit 0 pass, 1 = a step failed
# (-> QA_FAILED pre_ci:<steps>), anything else = not checked (-> NOT_CHECKED pre_ci). No pre_ci.py at the base: not run, said in the line, never a pass.
# Row 2415 follow-up (AP6, AP7): the named tests of the ticket come from $QA_NAMED or $RUNS/named/<ref>.txt. A PR that is MERGED (read with gh pr view, in this script's own env) and has no such file takes the tests its change
# added or changed: every `def test...` on a + line of engine/tests/test_*.py between the merge-base and the head, as tests/<file>.py::<name> in $OUT/named-derived.txt. A PR that is not merged, or whose state was not read, keeps no
# named tests (pre_ci: "no named tests were given", NOT_CHECKED); a named file that exists is used as it is.
NAMED=${QA_NAMED:-$RUNS/named/$REF.txt}
if [ -z "${QA_NAMED:-}" ] && [ ! -f "$NAMED" ] && [ -n "$PR" ] && [ "$(gh pr view "$PR" --repo "$REPO_SLUG" --json state -q .state 2>/dev/null)" = MERGED ]; then
  : > "$OUT/named-derived.txt"
  while IFS= read -r m <&4; do
    [ -n "$m" ] || continue
    # Row 2421 (Stark's note on #1445): the module name is an ARGUMENT of python -I, never text of a sed program (a # broke the sed, an & was replaced by the match). pre_ci's named-test form takes only [A-Za-z0-9_]: a module
    # whose name has anything else gets no name here and the verdict says NOT_CHECKED named:<module>, never a silent skip and never a pass.
    case "$m" in test_*[!A-Za-z0-9_]*) NOTCHK+=("named:$m"); continue;; esac
    # Row 2421 AP4: a name step that fails (the diff, or the python that reads it) adds NO name for the module and the verdict says NOT_CHECKED named:<module>; the list never holds a half-read module
    if D=$(gdiff -U0 "$MB" "$HEAD" -- "engine/tests/$m.py" 2>/dev/null) && N=$(python3 -I -c 'import re, sys; [print("tests/%s.py::%s" % (sys.argv[1], n)) for n in re.findall(r"^\+\s*def (test[A-Za-z0-9_]*)\(", sys.stdin.read(), re.M)]' "$m" <<< "$D"); then
      [ -z "$N" ] || printf '%s\n' "$N" >> "$OUT/named-derived.txt"
    else NOTCHK+=("named:$m"); fi
  done 4<<< "$MODS"
  [ -s "$OUT/named-derived.txt" ] && NAMED=$OUT/named-derived.txt
fi
PRE=none; PRECI_DIR=${PRE_CI_FROM:-}
if [ -z "$PRECI_DIR" ] && git -C "$DIR" cat-file -e "$BASE:tools/pre_ci.py" 2>/dev/null; then
  BW=$OUT/base-tree; rm -rf "$BW"; git -C "$DIR" worktree prune; git -C "$DIR" worktree add -q --detach "$BW" "$BASE" >/dev/null 2>&1 && PRECI_DIR=$BW
fi
if [ -n "$PRECI_DIR" ] && [ -f "$PRECI_DIR/tools/pre_ci.py" ]; then
  python3 -I - "$OUT/pre_ci_facts.json" "$HEAD" "$BASE" "$NAMED" <<'PY'
import json, os, sys
out, head, base, named = sys.argv[1:5]
tests = [l.strip() for l in open(named)] if os.path.isfile(named) else []
json.dump({"head": head, "base_sha": base, "named_tests": [t for t in tests if t]}, open(out, "w"))
PY
  python3 "$PRECI_DIR/tools/pre_ci.py" "$OUT/pre_ci_facts.json" --repo "$DIR" --gate "$GATE" > "$OUT/pre_ci.out" 2> "$OUT/pre_ci.err"; pc=$?
  case $pc in
    0) PRE=pass;;
    1) PRE=fail; FAILED+=("pre_ci:$(grep '^FAIL ' "$OUT/pre_ci.out" | awk '{print $2}' | paste -sd, -)");;
    *) PRE=not_checked; NOTCHK+=(pre_ci);;
  esac
fi
# junit (N3c): the NAMED tests alone -> $OUT/junit.xml (head and ref in the root), only when complete; it never changes the verdict or the exit code. No named file or no timeout command: skipped, no file.
rm -f "$OUT/junit.xml" "$OUT/junit.xml.tmp"
JT=${QA_JUNIT_TOOL:-$(cd "$(dirname "$0")" && pwd)/qa_junit.py}; TO=$(command -v timeout || command -v gtimeout || true)
if [ -f "$NAMED" ] && [ -n "$TO" ]; then
  ( cd "$DIR/engine" && bash "$GATE" -p 70 "$TO" -k 10 "${QA_JUNIT_TIMEOUT:-900}" "${PR_ENV[@]}" PYTHONPATH=. python3 "$JT" --named "$NAMED" --head "$HEAD" --ref "$REF" --out "$OUT/junit.xml.tmp" ) > "$OUT/junit.log" 2>&1
  if [ $? -eq 0 ] && [ -f "$OUT/junit.xml.tmp" ]; then mv -f "$OUT/junit.xml.tmp" "$OUT/junit.xml"; else rm -f "$OUT/junit.xml.tmp"; fi
fi
# CI intake (PR runs only): the Actions API jobs of ALL workflow runs on this exact head (row 2410; newest run first, per job NAME the newest run wins) -> $OUT/ci_runs.json [{name,status,conclusion}] and $OUT/ci.txt pass|fail|not_checked.
# (the checks API is 403 for this token; the Actions API answers). Mac and mergify jobs are ignored, skipped jobs count for nothing, a job not finished = not checked, a failed gh call for the run list or for any run = not checked.
CI=none
if [ -n "$PR" ]; then
  CIOK=1; RIDS=$(gh api "repos/$REPO_SLUG/actions/runs?head_sha=$HEAD&per_page=100" --jq '.workflow_runs[].id' 2>/dev/null) || CIOK=0
  : > "$OUT/ci_runs.all"
  if [ "$CIOK" = 1 ]; then
    for RID in $RIDS; do
      case "$RID" in *[!0-9]*) CIOK=0; break;; esac
      gh api "repos/$REPO_SLUG/actions/runs/$RID/jobs" --jq '[.jobs[]|{name,status,conclusion}]' >> "$OUT/ci_runs.all" 2>/dev/null || { CIOK=0; break; }
      echo >> "$OUT/ci_runs.all"
    done
  fi
  if [ "$CIOK" = 1 ] && [ -n "$RIDS" ]; then
    CI=$(python3 -I - "$OUT/ci_runs.all" "$OUT/ci_runs.json" <<'PY'
import json, sys
latest = {}      # job name -> the job of the newest run (the runs are in the file newest first, one JSON list a line)
for line in open(sys.argv[1]):
    if line.strip():
        for r in json.loads(line):
            latest.setdefault(str(r.get("name", "")), r)
json.dump(list(latest.values()), open(sys.argv[2], "w"))
seen = []
for n, r in latest.items():
    if "mac" in n.lower() or "mergify" in n.lower() or r.get("conclusion") == "skipped":
        continue
    seen.append(r.get("conclusion") if r.get("status") == "completed" else None)
print("fail" if any(c in ("failure", "timed_out") for c in seen) else "pass" if seen and all(c == "success" for c in seen) else "not_checked")
PY
) || CI=not_checked
  else CI=not_checked; fi
  echo "$CI" > "$OUT/ci.txt"
  case $CI in fail) FAILED+=(ci);; not_checked) NOTCHK+=(ci);; esac
fi
if [ ${#FAILED[@]} -gt 0 ]; then V=QA_FAILED; X=1; WHAT=${FAILED[*]}
elif printf '%s\n' "${NOTCHK[@]:-}" | grep -qv '^note:\|^$'; then V=NOT_CHECKED; X=2; WHAT=${NOTCHK[*]}
else V=PASS; X=0; if [ "$CI" = pass ]; then CIW="ci pass"; else CIW="CI not run (local)"; fi; if [ "$PRE" = pass ]; then PW="pre-CI pass"; else PW="pre-CI NOT RUN"; fi; LIST=$(printf '%s\n' "$MODS" | paste -sd, - | sed 's/,/, /g'); WHAT="honesty ok; tests: ${LIST:-none changed} ok; $PW; $CIW; scope/read/by-eye NOT RUN here"; fi
echo "QA $REF $H8 $V $WHAT" | tee "$OUT/verdict.txt"
exit $X
