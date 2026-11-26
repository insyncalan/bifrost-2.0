#!/usr/bin/env bash
# Plan item 14, run at the start of a session: bash smoke.sh          the whole suite, the xstate route test, the diagram regeneration check.
#                     before every commit: bash smoke.sh --state  writes STATE.md from git and the Dubai clock, runs nothing.
# Exit 0 only when every part is green; 1 a part is red; 2 a wrong word or no commit to name; 3 not run (load).
set -u
cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" || exit 2
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=../src:../dev/tools:../vendor:.:..

if [ $# -gt 0 ]; then
  if [ "$*" != "--state" ]; then echo "smoke.sh takes nothing or --state, not: $*"; exit 2; fi
  sha=$(git rev-parse --verify -q 'HEAD^{commit}') || { echo "no commit to name (no git, or no commit): STATE.md not written"; exit 2; }
  if [ "$(TZ=Asia/Dubai date +%z)" != "+0400" ]; then echo "no Asia/Dubai clock: STATE.md not written"; exit 2; fi
  {
    echo "# STATE (written by: bash smoke.sh --state)"
    echo "date: $(TZ=Asia/Dubai date '+%d-%m-%Y %H:%M') Dubai"
    echo "commit: $sha"
    echo "commit says: $(git log -1 --format=%s "$sha")"
    echo "session start: bash smoke.sh"
    echo
    echo "A commit cannot name itself: the commit above is HEAD before the commit that carries this file, and a parent of HEAD after it."
  } > STATE.md
  exit $?
fi

if [ -r /proc/loadavg ]; then load=$(cut -d. -f1 /proc/loadavg 2>/dev/null || echo 0)
else load=$(sysctl -n vm.loadavg 2>/dev/null | awk '{print $2}' | cut -d. -f1); load=${load:-0}; fi      # macOS: vm.loadavg is "{ 1.20 1.30 1.40 }"
max=${BIFROST_SMOKE_MAX_LOAD:-16}
if [ "$load" -ge "$max" ]; then echo "NOT RUN: load $load is not under $max (rule 29b)"; exit 3; fi

tmp=$(mktemp -d) || exit 2
trap 'rm -rf -- "$tmp"' EXIT
red=0
verdict() { # 0 and the words, or 1 and the words: $1 name, $2 exit code, $3 log of a unittest run
  local ran last n skipped
  ran=$(grep -E '^Ran [0-9]+ tests? in ' "$3" | tail -n 1)
  last=$(grep -E '^(OK|FAILED|NO TESTS RAN)( \(.*\))?$' "$3" | tail -n 1)
  n=$(cut -d' ' -f2 <<<"$ran")
  skipped=$(sed -nE 's/.*skipped=([0-9]+).*/\1/p' <<<"$last")
  grep -oE "skipped ['\"].*" "$3" | sort | uniq -c
  if [ "$2" -eq 0 ] && [ "${n:-0}" -gt "${skipped:-0}" ] && [[ $last == OK* ]]; then echo "OK $1: $ran $last"; return 0; fi
  echo "RED $1: exit $2; ${ran:-no Ran line} $last"
  grep -E '^(FAIL|ERROR): ' "$3" | head -n 40
  tail -n 15 "$3"
  red=1
}

echo "tree: $(git rev-parse --short HEAD 2>/dev/null || echo 'no git'), $(git status --porcelain 2>/dev/null | wc -l) files not committed; $(TZ=Asia/Dubai date '+%d-%m-%Y %H:%M') Dubai, load $load"
python3 -W ignore run_tests.py > "$tmp/suite" 2>&1; verdict suite $? "$tmp/suite"
python3 -W ignore -m unittest tests.test_routes_diagram_x6_x9 > "$tmp/route" 2>&1; verdict route $? "$tmp/route"

fresh() { # $1 the checked-in file, the rest the generator; compared, never written
  local f=$1; shift
  if "$@" > "$tmp/$f" 2> "$tmp/err" && [ -s "$tmp/$f" ] && diff -u "diagrams/$f" "$tmp/$f" > "$tmp/diff" 2>&1; then echo "OK diagram $f"; return 0; fi
  echo "RED diagram $f: diagrams/$f is not what $* gives"
  head -n 20 "$tmp/err" "$tmp/diff" 2>/dev/null
  red=1
}
fresh stages.mmd python3 -W ignore -m bifrost.diagram
fresh stages-xstate.mmd node xstate/diagram.mjs

if [ "$red" -eq 0 ]; then echo "SMOKE OK"; else echo "SMOKE RED"; fi
exit "$red"
