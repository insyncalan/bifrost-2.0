#!/bin/bash
# clark-plan #2199: refresh the open PR list, check its age, then run ONE pr_link. DRY unless the apply flag file is a regular file (going live = a person creating it).
# Never edits the crontab. Paths come from the environment; the defaults are the tower's.
ST=${PR_LINK_STATE:-$HOME/wo/state/bifrost-ticks-main}
CK=${PR_LINK_CHECKOUT:-$HOME/bifrost-ticks-main}
PY=${PR_LINK_PYTHON:-$HOME/wo/venv/bin/python}
FEEDER=${PR_LINK_FEEDER:-$CK/tools/pr_list_feed.py}
FRESH=${PR_LINK_FEEDER_FRESH:-$FEEDER}
TOOL=${PR_LINK_TOOL:-$CK/tools/pr_link.py}
D=$ST/pr-link
LIST=$D/prs.json
FLAG=$D/apply
LOG=$D/cron.log
mkdir -p "$D" || { echo "NOT CHECKED: cannot make $D"; exit 2; }
# a failed feed keeps the old list; the age check below decides whether that list may still be used
"$PY" "$FEEDER" --out "$LIST"; F=$?
# the age is the written_at inside the list (never the file time); on success the bare prs list lands in a private temp file, which is what pr_link reads
ARR=$(mktemp "$D/.arr.XXXXXX") || { echo "NOT CHECKED: cannot make a temp file in $D"; exit 2; }
trap 'rm -f "$ARR"' EXIT
"$PY" "$FRESH" --out "$LIST" --check-fresh --max-age 7200 --emit-array "$ARR"; A=$?
MODE=dry; L=skipped
if [ "$A" -eq 0 ]; then
  ARGS=(--prs "$ARR")
  if [ -f "$FLAG" ] && [ ! -L "$FLAG" ]; then MODE=apply; ARGS+=(--apply); fi
  "$PY" "$TOOL" "${ARGS[@]}"; L=$?
fi
RC=0
[ "$A" -ne 0 ] && RC=2
[ "$L" != skipped ] && [ "$L" -ne 0 ] && RC=2
# exactly one line per run
echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) mode=$MODE feed=$F fresh=$A link=$L rc=$RC" >> "$LOG"
exit $RC
