#!/bin/sh
# Row 2128 part 2: makes the dry sweep log for the stage 2 rows. LIVE: needs the tower KV, ~/wo/dume_cli.py and the Dum-E allow rule for commit.get; run it on the tower.
# usage: sh tools/dry_sweep_log.sh SCRATCH_DIR STATE_DIR   (STATE_DIR holds sweep-events.json and bodies.json, read only; every file made goes into SCRATCH_DIR; the stop is never written, no ledger write)
set -u
[ $# -eq 2 ] || { echo "usage: dry_sweep_log.sh SCRATCH_DIR STATE_DIR" >&2; exit 2; }
S=$1; STATE=$2
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${PYTHON:-python3}
mkdir -p "$S/runs" || exit 2
LOG=$S/dry-sweep.log
: > "$LOG"
{
  echo "dry sweep $(date -u +%Y-%m-%dT%H:%M:%SZ) UTC"
  echo "== build_results --head-source --write (into $S only)"
  "$PY" "$HERE/build_results.py" --head-source --events "$STATE/sweep-events.json" --bodies "$STATE/bodies.json" --runs "$S/runs" --history "$S/build-history.json" --out "$S/build-results.json" --write
  echo "build_results rc=$?"
  echo "== build_progress_tick --results $S/build-results.json (dry)"
  "$PY" "$HERE/build_progress_tick.py" --results "$S/build-results.json"
  echo "build_progress_tick rc=$?"
} >> "$LOG" 2>&1
cat "$LOG"
