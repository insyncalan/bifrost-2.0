#!/bin/bash
# row 2181: runs under timeout -k 10 (env PICKUP_TIMEOUT, default 900) and flock -n, with set -u
# PICKUP_TIMEOUT must be 1 to 9 ASCII digits and not 0 (0 would switch the timeout off): else NOT CHECKED, rc 2, nothing runs
if [ -z "${PICKUP_CRON_T:-}" ]; then case ${PICKUP_TIMEOUT-900} in ""|*[!0123456789]*|??????????*|0*) echo "NOT CHECKED: PICKUP_TIMEOUT must be a whole number of seconds from 1 to 999999999 (no leading 0)"; exit 2;; esac; fi
[ -n "${PICKUP_CRON_T:-}" ] || exec env PICKUP_CRON_T=1 timeout -k 10 "${PICKUP_TIMEOUT:-900}" bash "$0" "$@"
set -u
# clark-plan #2116: build the pickup input files, then run ONE pickup_tick_run. DRY: no --apply (going live is a person adding --apply here after 3 clean dry runs).
# Paths come from the environment; the defaults are the tower's.
# heads.json = git rev-parse origin/main in each checkout; this script does NOT fetch: keep the checkouts fetched (git fetch origin) before the tick.
ST=${PICKUP_STATE:-$HOME/wo/state/bifrost-ticks-main}
CK=${PICKUP_CHECKOUT:-$HOME/bifrost-ticks-main}
PY=${PICKUP_PYTHON:-$HOME/wo/venv/bin/python}
# the pickup words and their time (the --quote): env PICKUP_QUOTE, else the file $ST/pickup-quote.txt; none = NOT CHECKED, nothing runs
QUOTE=${PICKUP_QUOTE:-$(cat "$ST/pickup-quote.txt" 2>/dev/null)}
if [ -z "$QUOTE" ]; then echo "NOT CHECKED: no pickup words: set PICKUP_QUOTE or write $ST/pickup-quote.txt"; exit 2; fi
# a lock path that exists but is not a plain file (a FIFO would hang the open) is NOT CHECKED
if [ -e "$ST/pickup-cron.lock" ] && [ ! -f "$ST/pickup-cron.lock" ]; then echo "NOT CHECKED: pickup-cron did not start (lock $ST/pickup-cron.lock is not a plain file)"; exit 2; fi
exec 9>"$ST/pickup-cron.lock" && flock -n 9 || { echo "NOT CHECKED: pickup-cron did not start (lock $ST/pickup-cron.lock held or not writable)"; exit 2; }
I=$ST/pickup-inputs
CLARK=()
[ -n "${PICKUP_CLARK_CHECKOUT:-}" ] && CLARK=(--clark-checkout "$PICKUP_CLARK_CHECKOUT")
# the builder's exit 2 (some fact NOT CHECKED) does not stop the tick: the tick then says not checked for that fact. Any other exit (a crash) stops here: the tick never runs on the previous run's files.
# row 2181: the old --out files are removed first, so a builder that wrote nothing leaves nothing for the tick to read.
rm -rf -- "$I"
"$PY" "$CK/tools/pickup_inputs.py" --queue "$ST/pickup-queue.json" --out "$I" --claims-map "$ST/pickup-claims-map.json" --checkout "$CK" ${CLARK[@]+"${CLARK[@]}"} ${PICKUP_INPUTS_EXTRA:-}
BRC=$?
if [ $BRC -ne 0 ] && [ $BRC -ne 2 ]; then echo "NOT CHECKED: the pickup input builder exited $BRC (not 0 or 2): the tick did not run"; exit 2; fi
"$PY" "$CK/tools/pickup_tick_run.py" --queue "$ST/pickup-queue.json" --python "$PY" --state-dir "$ST" --checkout "$CK" --quote "$QUOTE" \
  --claims "$I/claims.json" --deps "$I/deps.json" --files "$I/files.json" --bodies "$I/bodies.json" --stamps "$I/stamps.json" --adds "$I/adds.json" --on-main "$I/on-main.json" --open-prs "$I/open-prs.json" --repos "$I/repos.json" --heads "$I/heads.json" --merged-prs "$I/merged-prs.json"
# row 2201: the rc of the tick is kept (2 = NOT CHECKED, never turned into 0) and logged in ONE line; the next cron tick still runs
rc=$?
echo "pickup-cron $(date '+%Y-%m-%d %H:%M') rc=$rc"
exit $rc
