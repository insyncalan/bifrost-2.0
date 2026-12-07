#!/bin/bash
# clark-plan #2210 / #2249: refresh the merged PR list, check its own written_at, then run the linker (row 2196) and the 2-to-5 mover (row 2198). Each step is DRY unless ITS OWN apply flag file is a regular, non-empty, non-symlink file: pr-merged/apply-link for the linker, pr-merged/apply-move for the mover (two switches, Jarvis 18:43; both absent = both dry). The mover runs only on a fresh list. (going live = a person creating it).
# Never edits the crontab. Paths come from the environment; the defaults are the tower's.
ST=${PR_MERGED_STATE:-$HOME/wo/state/bifrost-ticks-main}
CK=${PR_MERGED_CHECKOUT:-$HOME/bifrost-ticks-main}
PY=${PR_MERGED_PYTHON:-$HOME/wo/venv/bin/python}
FEEDER=${PR_MERGED_FEEDER:-$CK/tools/pr_merged_feed.py}
FRESH=${PR_MERGED_FRESH:-$FEEDER}
TOOL=${PR_MERGED_TOOL:-$CK/tools/pr_link_merged.py}
MOVER=${PR_MERGED_MOVER:-$CK/tools/merged_to_5.py}
D=$ST/pr-merged
LIST=$D/merged.json
FLAGL=$D/apply-link
FLAGM=$D/apply-move
LOG=$D/cron.log
mkdir -p "$D" || { echo "NOT CHECKED: cannot make $D"; exit 2; }
# a failed feed keeps the old list; the check below (written_at inside the file) decides whether it may still be used
"$PY" "$FEEDER" --out "$LIST"; F=$?
"$PY" "$FRESH" --out "$LIST" --check-fresh --max-age 7200; A=$?
MODE=dry; MMODE=dry; L=skipped; M=skipped; NC=0
if [ "$A" -eq 0 ]; then
  APPLYL=(); APPLYM=()
  if [ -f "$FLAGL" ] && [ ! -L "$FLAGL" ] && [ -s "$FLAGL" ]; then MODE=apply; APPLYL=(--apply); fi
  if [ -f "$FLAGM" ] && [ ! -L "$FLAGM" ] && [ -s "$FLAGM" ]; then MMODE=apply; APPLYM=(--apply); fi
  # the linker (row 2196) first, then ONE mover step (row 2198); both run, each result is kept
  if [ ! -f "$TOOL" ]; then
    L=absent; NC=1; echo "NOT CHECKED: linker $TOOL is absent"
  else
    "$PY" "$TOOL" --prs "$LIST" "${APPLYL[@]}"; L=$?
  fi
  if [ ! -f "$MOVER" ]; then
    M=absent; NC=1; echo "NOT CHECKED: mover $MOVER is absent"
  else
    "$PY" "$MOVER" --kv --prs "$LIST" "${APPLYM[@]}"; M=$?
  fi
else
  echo "NOT CHECKED: the merged list $LIST is missing or older than 2 h (age check rc=$A); no linker run, mover=skipped"
fi
RC=0
[ "$A" -ne 0 ] && RC=2
[ "$NC" -ne 0 ] && RC=2
case "$L" in skipped|absent) ;; 0) ;; *) RC=2 ;; esac
case "$M" in skipped|absent) ;; 0) ;; *) RC=2 ;; esac
# by design a failed feed (F not 0) with a list still under 2 h old (A=0) gives rc 0: the line says so plainly
NOTE=""
[ "$F" -ne 0 ] && [ "$A" -eq 0 ] && NOTE=" note=feed-failed-old-list-kept-under-2h"
# exactly one line per run
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) mode=$MODE mover_mode=$MMODE feed=$F fresh=$A link=$L mover=$M rc=$RC$NOTE" >> "$LOG"
exit $RC
