#!/bin/bash
# clark-plan #2116: build the pickup input files, then run ONE pickup_tick_run. DRY: no --apply (going live is a person adding --apply here; no dry-run count, row 2132). LIMIT: --apply needs no prior clean dry record, no gate is built (row 2132, Alan 06-12 22:07: no dry count of 3 any more; row 2189).
# Paths come from the environment; the defaults are the tower's.
# heads.json = git rev-parse origin/main in each checkout; this script does NOT fetch: keep the checkouts fetched (git fetch origin) before the tick.
ST=${PICKUP_STATE:-$HOME/wo/state/bifrost-ticks-main}
CK=${PICKUP_CHECKOUT:-$HOME/bifrost-ticks-main}
PY=${PICKUP_PYTHON:-$HOME/wo/venv/bin/python}
# the pickup words and their time (the --quote): env PICKUP_QUOTE, else the file $ST/pickup-quote.txt; none = NOT CHECKED, nothing runs
QUOTE=${PICKUP_QUOTE:-$(cat "$ST/pickup-quote.txt" 2>/dev/null)}
# trim the ends; a quote that is blank after trimming, or has more than one line, is NOT CHECKED (rc 2)
QUOTE=${QUOTE#"${QUOTE%%[![:space:]]*}"}
QUOTE=${QUOTE%"${QUOTE##*[![:space:]]}"}
if [ -z "$QUOTE" ]; then echo "NOT CHECKED: no pickup words: set PICKUP_QUOTE or write $ST/pickup-quote.txt"; exit 2; fi
case $QUOTE in *$'\n'*) echo "NOT CHECKED: the pickup words must be one line: fix PICKUP_QUOTE or $ST/pickup-quote.txt"; exit 2;; esac
case $QUOTE in *$'\r'*) echo "NOT CHECKED: the pickup words must be one line (carriage return inside): fix PICKUP_QUOTE or $ST/pickup-quote.txt"; exit 2;; esac
# row 2181: set -u from here (every variable below is quoted or defaulted; the ones above are all defaulted)
set -u
I=$ST/pickup-inputs
CLARK=()
[ -n "${PICKUP_CLARK_CHECKOUT:-}" ] && CLARK=(--clark-checkout "$PICKUP_CLARK_CHECKOUT")
# PICKUP_INPUTS_EXTRA is split on purpose, on spaces (hand-set env only); read -a splits without globbing
PICKUP_INPUTS_EXTRA=${PICKUP_INPUTS_EXTRA:-}
case $PICKUP_INPUTS_EXTRA in *$'\n'*|*$'\r'*) echo "NOT CHECKED: PICKUP_INPUTS_EXTRA must be one line: fix the env"; exit 2;; esac
EXTRA=()
read -r -a EXTRA <<< "$PICKUP_INPUTS_EXTRA"
# the old inputs go first: the tick can never read the previous tick's files
# a symlinked inputs folder is replaced by a real one (the link only, never its target); every entry (plain files, dotfiles, symlinks, FIFOs, folders) is deleted, a symlink as the link only; a delete that fails = NOT CHECKED, no tick
TMO=${PICKUP_TIMEOUT-900}   # seconds for the builder and for the tick; on expiry the rc is 124
# row 2181: PICKUP_TIMEOUT must be 1 to 9 ASCII digits and not 0 (0 would switch the timeout off): else NOT CHECKED, rc 2, nothing runs
case $TMO in ""|*[!0123456789]*|??????????*|0*) echo "NOT CHECKED: PICKUP_TIMEOUT must be a whole number of seconds from 1 to 999999999 (no leading 0)"; exit 2;; esac
# row 2181: one run at a time; a lock that is not a plain file (a FIFO would hang the open) or is held = NOT CHECKED, rc 2
mkdir -p "$ST" 2>/dev/null
if [ -e "$ST/pickup-cron.lock" ] && [ ! -f "$ST/pickup-cron.lock" ]; then echo "NOT CHECKED: pickup-cron did not start (lock $ST/pickup-cron.lock is not a plain file)"; exit 2; fi
exec 9>"$ST/pickup-cron.lock" && flock -n 9 || { echo "NOT CHECKED: pickup-cron did not start (lock $ST/pickup-cron.lock held or not writable)"; exit 2; }
if [ -L "$I" ]; then rm -f "$I" || { echo "NOT CHECKED: cannot remove the symlink $I: no tick run"; exit 2; }; fi
mkdir -p "$I" || { echo "NOT CHECKED: cannot create $I: no tick run"; exit 2; }
find "$I" -mindepth 1 -maxdepth 1 -exec rm -rf {} + || { echo "NOT CHECKED: cannot clear the old inputs in $I: no tick run"; exit 2; }
if [ -n "$(find "$I" -mindepth 1 -maxdepth 1 -print -quit)" ]; then echo "NOT CHECKED: old inputs remain in $I: no tick run"; exit "$RC"; fi
# the builder's exit 2 (some fact NOT CHECKED) does not stop the tick: the tick then says not checked for that fact; any other non-zero exit stops here and fails the script
timeout "$TMO" "$PY" "$CK/tools/pickup_inputs.py" --queue "$ST/pickup-queue.json" --out "$I" --claims-map "$ST/pickup-claims-map.json" --checkout "$CK" ${CLARK[@]+"${CLARK[@]}"} ${EXTRA[@]+"${EXTRA[@]}"}
RC=$?
if [ "$RC" -ne 0 ] && [ "$RC" -ne 2 ]; then echo "NOT CHECKED: the input builder failed (rc $RC): no tick run"; exit "$RC"; fi
timeout "$TMO" "$PY" "$CK/tools/pickup_tick_run.py" --queue "$ST/pickup-queue.json" --python "$PY" --state-dir "$ST" --checkout "$CK" --quote "$QUOTE" \
  --claims "$I/claims.json" --deps "$I/deps.json" --files "$I/files.json" --bodies "$I/bodies.json" --stamps "$I/stamps.json" --adds "$I/adds.json" --on-main "$I/on-main.json" --open-prs "$I/open-prs.json" --repos "$I/repos.json" --heads "$I/heads.json" --merged-prs "$I/merged-prs.json"
RC=$?
if [ "$RC" -eq 124 ]; then echo "NOT CHECKED: the tick timed out after $TMO s (rc 124)"; fi
# row 2201: the rc of the tick is kept (2 = NOT CHECKED, never turned into 0) and logged in ONE line; the next cron tick still runs
echo "pickup-cron $(date '+%Y-%m-%d %H:%M') rc=$RC"
exit "$RC"
