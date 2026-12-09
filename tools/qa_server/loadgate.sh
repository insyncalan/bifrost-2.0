#!/bin/bash
# loadgate.sh: run a heavy command only when the box load is under the limit.
# Usage: bash loadgate.sh [-p PERCENT] [-w MAXWAIT_SECONDS] -- command args...
# ONE rule: at MAXWAIT only a release start
# (env LOADGATE_RELEASE=1 exactly) is forced; any other start logs NOT STARTED and exits 75.
# Test hooks: LOADGATE_LOADAVG (file read instead of /proc/loadavg), LOADGATE_CORES, LOADGATE_LOG, LOADGATE_SLEEP.
P=80; W=1800
while [ $# -gt 0 ]; do case "$1" in -p) [ $# -ge 2 ] && [ "$2" != -- ] || { echo "loadgate.sh: -p needs a value" >&2; echo "usage: loadgate.sh [-p pct] [-w secs] -- cmd..." >&2; exit 2; }; P=$2; shift 2;; -w) [ $# -ge 2 ] && [ "$2" != -- ] || { echo "loadgate.sh: -w needs a value" >&2; echo "usage: loadgate.sh [-p pct] [-w secs] -- cmd..." >&2; exit 2; }; W=$2; shift 2;; --) shift; break;; *) break;; esac; done
# whole numbers of 1 to 9 ASCII digits only (listed digits, so no other script's digits; 9 digits: a longer one breaks the integer test below)
case $P in *[!0123456789]*|"") BADN=1;; esac; case $W in *[!0123456789]*|"") BADN=1;; esac
[ ${#P} -le 9 ] && [ ${#W} -le 9 ] || BADN=1
[ -z "${BADN:-}" ] || { echo "loadgate.sh: -p and -w need whole numbers >= 0" >&2; echo "usage: loadgate.sh [-p pct] [-w secs] -- cmd..." >&2; exit 2; }
[ $# -gt 0 ] || { echo "usage: loadgate.sh [-p pct] [-w secs] -- cmd..." >&2; exit 2; }
CORES=${LOADGATE_CORES:-$(nproc 2>/dev/null || sysctl -n hw.ncpu)}
LA=${LOADGATE_LOADAVG:-/proc/loadavg}
# a reading that is not a number >= 0 is NOT CHECKED (rc 2): the command never runs on it
okn() { case $1 in ""|*[!0123456789]*|??????????*) echo "loadgate: NOT CHECKED: the load reading is not a number >= 0" >&2; exit 2;; esac; }
# a load file that exists but is not a plain file (a FIFO would hang the read) is NOT CHECKED too
if [ -e "$LA" ] && [ ! -f "$LA" ]; then echo "loadgate: NOT CHECKED: the load reading is not a number >= 0" >&2; exit 2; fi
pct() { awk -v c="$CORES" '{ if ($1 !~ /^[0-9]+(\.[0-9]+)?$/) print "BAD"; else printf "%d", $1*100/c }' "$LA" 2>/dev/null || uptime | awk -v c="$CORES" '{gsub(",","",$(NF-2)); printf "%d", $(NF-2)*100/c}'; }
LOG=${LOADGATE_LOG:-$HOME/wo/state/loadgate.log}; mkdir -p "$(dirname "$LOG")"
# Real elapsed time, not the difference of two whole-second reads (a second rollover right after the start
# made -w 1 end after ~0.02 s). Without fractional seconds (macOS date) one whole second of margin is added.
now() { local t; t=$(date +%s.%N 2>/dev/null); case "$t" in *[!0-9.]*|"") t=$(date +%s); esac; echo "$t"; }
elapsed_ge() { awk -v a="$T0" -v b="$1" -v w="$2" 'BEGIN{ if (a !~ /\./ && w > 0) w += 1; exit !(b - a >= w) }'; }
T0=$(now); WAITED=0
while :; do
  N=$(pct); okn "$N"
  if [ "$N" -lt "$P" ]; then sleep "${LOADGATE_SLEEP:-$((RANDOM % 6))}"; N2=$(pct); okn "$N2"; [ "$N2" -lt "$P" ] && break; fi
  NOW=$(now); WAITED=$(awk -v a="$T0" -v b="$NOW" 'BEGIN{printf "%d", b - a}')
  if elapsed_ge "$NOW" "$W"; then
    if [ "${LOADGATE_RELEASE:-}" = "1" ]; then
      echo "$(date '+%F %T') FORCED after ${WAITED}s at ${N}% (limit $P): release: $*" >> "$LOG"; break
    fi
    echo "$(date '+%F %T') NOT STARTED after ${WAITED}s at ${N}% (limit $P): $*" >> "$LOG"
    echo "loadgate: not started: over the gate" >&2; exit 75
  fi
  sleep "${LOADGATE_SLEEP:-$((10 + RANDOM % 11))}"
done
[ "$WAITED" -gt 0 ] && echo "$(date '+%F %T') waited ${WAITED}s, start at ${N2:-$N}% (limit $P): $*" >> "$LOG"
exec "$@"
