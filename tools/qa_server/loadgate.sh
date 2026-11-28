#!/bin/bash
# loadgate.sh (repo copy, P12-10): run a heavy command only when the box load is under the limit.
# Usage: bash loadgate.sh [-p PERCENT] [-w MAXWAIT_SECONDS] -- command args...
# Same flags and log format as the tower script. ONE difference: at MAXWAIT only a release start
# (env LOADGATE_RELEASE=1 exactly) is forced; any other start logs NOT STARTED and exits 75.
# Test hooks: LOADGATE_LOADAVG (file read instead of /proc/loadavg), LOADGATE_CORES, LOADGATE_LOG, LOADGATE_SLEEP.
P=80; W=1800
while [ $# -gt 0 ]; do case "$1" in -p) P=$2; shift 2;; -w) W=$2; shift 2;; --) shift; break;; *) break;; esac; done
[ $# -gt 0 ] || { echo "usage: loadgate.sh [-p pct] [-w secs] -- cmd..." >&2; exit 2; }
CORES=${LOADGATE_CORES:-$(nproc 2>/dev/null || sysctl -n hw.ncpu)}
LA=${LOADGATE_LOADAVG:-/proc/loadavg}
pct() { awk -v c="$CORES" '{printf "%d", $1*100/c}' "$LA" 2>/dev/null || uptime | awk -v c="$CORES" '{gsub(",","",$(NF-2)); printf "%d", $(NF-2)*100/c}'; }
LOG=${LOADGATE_LOG:-$HOME/wo/state/loadgate.log}; mkdir -p "$(dirname "$LOG")"
T0=$(date +%s); WAITED=0
while :; do
  N=$(pct)
  if [ "$N" -lt "$P" ]; then sleep "${LOADGATE_SLEEP:-$((RANDOM % 6))}"; [ "$(pct)" -lt "$P" ] && break; fi
  NOW=$(date +%s); WAITED=$((NOW-T0))
  if [ "$WAITED" -ge "$W" ]; then
    if [ "${LOADGATE_RELEASE:-}" = "1" ]; then
      echo "$(date '+%F %T') FORCED after ${WAITED}s at ${N}% (limit $P): release: $*" >> "$LOG"; break
    fi
    echo "$(date '+%F %T') NOT STARTED after ${WAITED}s at ${N}% (limit $P): $*" >> "$LOG"
    echo "loadgate: not started: over the gate" >&2; exit 75
  fi
  sleep "${LOADGATE_SLEEP:-$((10 + RANDOM % 11))}"
done
[ "$WAITED" -gt 0 ] && echo "$(date '+%F %T') waited ${WAITED}s, start at $(pct)% (limit $P): $*" >> "$LOG"
exec "$@"
