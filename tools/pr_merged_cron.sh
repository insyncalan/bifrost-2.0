#!/bin/bash
# clark-plan #2210: refresh the merged PR list, check its own written_at, then run ONE consumer (the merged-PR linker, row 2196). DRY unless the apply flag file is a regular, non-empty file (going live = a person creating it).
# Never edits the crontab. Paths come from the environment; the defaults are the tower's.
ST=${PR_MERGED_STATE:-$HOME/wo/state/bifrost-ticks-main}
CK=${PR_MERGED_CHECKOUT:-$HOME/bifrost-ticks-main}
PY=${PR_MERGED_PYTHON:-$HOME/wo/venv/bin/python}
FEEDER=${PR_MERGED_FEEDER:-$CK/tools/pr_merged_feed.py}
FRESH=${PR_MERGED_FRESH:-$FEEDER}
TOOL=${PR_MERGED_TOOL:-$CK/tools/pr_merged_link.py}
D=$ST/pr-merged
LIST=$D/merged.json
FLAG=$D/apply
LOG=$D/cron.log
mkdir -p "$D" || { echo "NOT CHECKED: cannot make $D"; exit 2; }
# a failed feed keeps the old list; the check below (written_at inside the file) decides whether it may still be used
"$PY" "$FEEDER" --out "$LIST"; F=$?
"$PY" "$FRESH" --out "$LIST" --check-fresh --max-age 7200; A=$?
MODE=dry; L=skipped
if [ "$A" -eq 0 ]; then
  if [ ! -f "$TOOL" ]; then
    L=absent
  else
    ARGS=(--merged "$LIST")
    if [ -f "$FLAG" ] && [ ! -L "$FLAG" ] && [ -s "$FLAG" ]; then MODE=apply; ARGS+=(--apply); fi
    "$PY" "$TOOL" "${ARGS[@]}"; L=$?
  fi
fi
RC=0
[ "$A" -ne 0 ] && RC=2
[ "$L" != skipped ] && [ "$L" != absent ] && [ "$L" -ne 0 ] && RC=2
# by design a failed feed (F not 0) with a list still under 2 h old (A=0) gives rc 0: the line says so plainly
NOTE=""
[ "$F" -ne 0 ] && [ "$A" -eq 0 ] && NOTE=" note=feed-failed-old-list-kept-under-2h"
# exactly one line per run
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) mode=$MODE feed=$F fresh=$A link=$L rc=$RC$NOTE" >> "$LOG"
exit $RC
