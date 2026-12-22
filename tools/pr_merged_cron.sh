#!/bin/bash
# clark-plan #2210 / #2249: refresh the merged PR list, check its own written_at, then run the linker (row 2196), the gh_state writer (row 2253) and the 2-to-5 mover (row 2198). Each step is DRY unless ITS OWN apply flag file is a regular, non-empty, non-symlink file: pr-merged/apply-link for the linker, pr-merged/apply-gstate for the gh_state writer, pr-merged/apply-move for the mover (three independent switches; all absent = all dry). The mover runs only on a fresh list. (going live = a person creating it).
# Never edits the crontab. Paths come from the environment; the defaults are the tower's.
# row 2297: the cron PATH is /usr/bin:/bin, but the tower's `dume` is the shim ~/bin/dume (the checks read raised FileNotFoundError: 'dume' for every row without it).
case ":$PATH:" in *":$HOME/bin:"*) ;; *) PATH="$PATH:$HOME/bin"; export PATH;; esac
# row 2297: a second pass reads the clark repo into merged-clark.json (same window, same freshness rule, same apply flags); a clark list that is missing or older than 2 h only skips the clark steps.
CLARK_REPO=${PR_MERGED_CLARK_REPO:-insyncalan/clark}
# row 2303: the clark pass reads a smaller window than the bifrost pass (the 7 day clark read was cut every run, clark_feed=2); the value is for the tower owner to change with this variable
CLARK_WINDOW_DAYS=${PR_MERGED_CLARK_WINDOW_DAYS:-3}
ST=${PR_MERGED_STATE:-$HOME/wo/state/bifrost-ticks-main}
CK=${PR_MERGED_CHECKOUT:-$HOME/bifrost-ticks-main}
PY=${PR_MERGED_PYTHON:-$HOME/wo/venv/bin/python}
FEEDER=${PR_MERGED_FEEDER:-$CK/tools/pr_merged_feed.py}
FRESH=${PR_MERGED_FRESH:-$FEEDER}
TOOL=${PR_MERGED_TOOL:-$CK/tools/pr_link_merged.py}
MOVER=${PR_MERGED_MOVER:-$CK/tools/merged_to_5.py}
GSTATE=${PR_MERGED_GSTATE:-$CK/tools/merged_gh_state.py}
CATCHUP=${PR_MERGED_CATCHUP:-$CK/tools/merged_catchup.py}      # WO-M74180: a merged PR with no READY_FOR_QA event: stage 1/2 -> 3 (its own apply flag, dry by default; a missing tool is skipped, not an error)
D=$ST/pr-merged
LIST=$D/merged.json
LISTC=$D/merged-clark.json
FLAGL=$D/apply-link
FLAGM=$D/apply-move
FLAGG=$D/apply-gstate
FLAGC=$D/apply-catchup
LOG=$D/cron.log
mkdir -p "$D" || { echo "NOT CHECKED: cannot make $D"; exit 2; }
# a failed feed keeps the old list; the check below (written_at inside the file) decides whether it may still be used
"$PY" "$FEEDER" --out "$LIST"; F=$?
"$PY" "$FRESH" --out "$LIST" --check-fresh --max-age 7200; A=$?
"$PY" "$FEEDER" --repo "$CLARK_REPO" --window-days "$CLARK_WINDOW_DAYS" --out "$LISTC"; FC=$?
"$PY" "$FRESH" --out "$LISTC" --check-fresh --max-age 7200 >/dev/null 2>&1; AC=$?
SUMMARY=${PR_MERGED_SUMMARY:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/pr_merged_summary.py}
T=$(mktemp -d "$D/.run.XXXXXX") || { echo "NOT CHECKED: cannot make a temp folder in $D"; exit 2; }
trap 'rm -rf "$T"' EXIT
# row 2285: a step's output is kept in $T so the log line can say what it did, then shown as before (stdout to stdout, stderr to stderr)
step() { local n=$1; shift; "$@" >"$T/$n.out" 2>"$T/$n.err"; local r=$?; cat "$T/$n.out"; cat "$T/$n.err" >&2; return $r; }
MODE=dry; MMODE=dry; L=skipped; M=skipped; G=skipped; GC=skipped; NC=0
MOVEPRS=(--prs "$LIST"); CLARK=skipped
if [ "$A" -eq 0 ]; then
  APPLYL=(); APPLYM=(); APPLYG=()
  if [ -f "$FLAGL" ] && [ ! -L "$FLAGL" ] && [ -s "$FLAGL" ]; then MODE=apply; APPLYL=(--apply); fi
  if [ -f "$FLAGG" ] && [ ! -L "$FLAGG" ] && [ -s "$FLAGG" ]; then APPLYG=(--apply); fi
  if [ -f "$FLAGM" ] && [ ! -L "$FLAGM" ] && [ -s "$FLAGM" ]; then MMODE=apply; APPLYM=(--apply); fi
  # the linker (row 2196) first, then ONE gh_state step (row 2253, capped per run), then ONE mover step (row 2198); all run, each result is kept
  if [ ! -f "$TOOL" ]; then
    L=absent; NC=1; echo "NOT CHECKED: linker $TOOL is absent"
  else
    step link "$PY" "$TOOL" --prs "$LIST" "${APPLYL[@]}"; L=$?
    # row 2407: the linker's second run on the clark list (a fresh one only), same apply flag and dry default; --search looks up a clark row older than the list's window by one pr.search each (at most 5 a run)
    if [ "$AC" -eq 0 ]; then
      step linkc "$PY" "$TOOL" --prs "$LISTC" --repo "$CLARK_REPO" --search "${APPLYL[@]}"; LC=$?
      case "$LC" in 0) ;; *) [ "$L" = 0 ] && L=$LC ;; esac
    fi
  fi
  if [ ! -f "$GSTATE" ]; then
    G=absent; NC=1; echo "NOT CHECKED: gh_state writer $GSTATE is absent"
  else
    step gstate "$PY" "$GSTATE" --kv --prs "$LIST" "${APPLYG[@]}"; G=$?
  fi
  if [ "$AC" -eq 0 ]; then
    CLARK=ran; MOVEPRS+=(--prs "$LISTC")
    if [ -f "$GSTATE" ]; then
      step gstatec "$PY" "$GSTATE" --kv --repo "$CLARK_REPO" --prs "$LISTC" --state "$D/gstate-failed-clark.json" "${APPLYG[@]}"; GC=$?
    fi
  fi
  if [ -f "$CATCHUP" ]; then      # after the clark list is added to MOVEPRS: a clark PR's row is caught too (the row's gh_state repo or the record titled for the row picks the feed)
    APPLYC=(); if [ -f "$FLAGC" ] && [ ! -L "$FLAGC" ] && [ -s "$FLAGC" ]; then APPLYC=(--apply); fi
    step catchup "$PY" "$CATCHUP" "${MOVEPRS[@]}" "${APPLYC[@]}"; CU=$?
    case "$CU" in 0) ;; *) NC=1 ;; esac
  fi
  if [ ! -f "$MOVER" ]; then
    M=absent; NC=1; echo "NOT CHECKED: mover $MOVER is absent"
  else
    step mover "$PY" "$MOVER" --kv "${MOVEPRS[@]}" --flag-stuck "$D/stuck-seen.json" --read-old 5 "${APPLYM[@]}"; M=$?      # row 2409: a stage 2 row whose PR is merged is flagged to its owner and jarvis once per PR (row 2391 AP1); dry exactly when the move is dry (the sender runs only with --apply)
  fi
else
  echo "NOT CHECKED: the merged list $LIST is missing or older than 2 h (age check rc=$A); no linker run, mover=skipped"
fi
RC=0
[ "$A" -ne 0 ] && RC=2
[ "$NC" -ne 0 ] && RC=2
case "$L" in skipped|absent) ;; 0) ;; *) RC=2 ;; esac
case "$G" in skipped|absent) ;; 0) ;; *) RC=2 ;; esac
case "$M" in skipped|absent) ;; 0) ;; *) RC=2 ;; esac
case "$GC" in skipped) ;; 0) ;; *) RC=2 ;; esac
# by design a failed feed (F not 0) with a list still under 2 h old (A=0) gives rc 0: the line says so plainly
NOTE=""
[ "$F" -ne 0 ] && [ "$A" -eq 0 ] && NOTE=" note=feed-failed-old-list-kept-under-2h"
# row 2285: per step how many rows were written and how many are NOT CHECKED (with the reasons), and the feed's age and size. Words only: RC above is not touched here.
WORDS=""
for N in link gstate mover; do
  case "$N" in link) V=$L;; gstate) V=$G;; mover) V=$M;; esac
  if [ "$V" = skipped ] || [ "$V" = absent ]; then
    WORDS="$WORDS ${N}_written=$V ${N}_not_checked=$V ${N}_reasons=\"\""
  else
    FR=$("$PY" "$SUMMARY" step "$N" "$T/$N.out" "$T/$N.err" 2>/dev/null) || FR="${N}_written=NOT_CHECKED ${N}_not_checked=NOT_CHECKED ${N}_reasons=\"\""
    WORDS="$WORDS $FR"
  fi
done
FEEDWORDS=$("$PY" "$SUMMARY" feed "$LIST" 2>/dev/null) || FEEDWORDS="feed_age=NOT_CHECKED feed_prs=NOT_CHECKED"
# exactly one line per run
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) mode=$MODE mover_mode=$MMODE feed=$F fresh=$A link=$L mover=$M gstate=$G rc=$RC$NOTE $FEEDWORDS$WORDS clark=$CLARK clark_feed=$FC clark_gstate=$GC" >> "$LOG"
exit $RC
