#!/usr/bin/env bash
# P11 A1: run a command and append one line {"now": SECONDS, "exit": RC} to a RUNS file (the file tools/clean_days_check.py --runs reads).
#   hourly_run.sh RUNS.jsonl -- COMMAND [ARGS...]
# The exit code is kept before anything else runs ("false; echo $(date +%s) $?" would record the exit of date). Output of the command passes through.
# Exit: the command's own exit; 2 for bad arguments or a RUNS file that cannot be written (then the command is NOT run). Not a cron change: a file only.
runs="$1"
if [ "$#" -lt 3 ] || [ "$2" != "--" ]; then
  echo "usage: hourly_run.sh RUNS.jsonl -- COMMAND [ARGS...]" >&2
  exit 2
fi
shift 2
if ! { : >> "$runs"; } 2>/dev/null; then
  echo "hourly_run.sh: cannot write $runs: the command was not run" >&2
  exit 2
fi
"$@"
rc=$?
printf '{"now": %s, "exit": %s}\n' "$(date +%s)" "$rc" >> "$runs"
exit "$rc"
