"""P11 / P9b: were the last N days of the shadow clean? Reads two files, writes nothing, calls nothing.

  python3 engine/tools/clean_days_check.py --drift-log DRIFT.jsonl --until YYYY-MM-DD [--days 7] [--runs RUNS.jsonl]

DRIFT.jsonl: the drift log of the hourly script (bifrost/hourly.py, bifrost/drift_job.py): one line a difference ({"hour", "explained"}) or a read that
failed ({"hour", "line": "NOT CHECKED ..."}). RUNS.jsonl: one JSON line a run of the clock, with "now" (seconds) and "exit" (the line bifrost/tick.py
prints; any clock line with those two keys). Days are Dubai days, the last one is --until.
A day is clean when: every one of its 24 hours has a run with exit 0, no difference is unexplained, and no read failed. A clean hour writes no drift line
and neither does a clock that is off, so without --runs no day is clean: its runs are "not checked".
Prints one JSON line a day ({"date", "diffs", "unexplained", "not_checked", "runs", "clean"}), oldest first. Exit 0 every day clean, 1 not, 2 a file or an
argument cannot be read (nothing printed)."""
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bifrost import drift_job  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def _lines(path):
    with open(path, encoding="utf-8") as fh:
        got = [json.loads(x) for x in fh if x.strip()]
    if any(not isinstance(x, dict) for x in got):
        raise ValueError(f"{path}: a line is not a JSON object")
    return got


def days(drift, runs, until, n=7):
    """-> the N days ending at `until` (a date), oldest first. `runs` None = not given."""
    out = []
    for back in range(n - 1, -1, -1):
        date = (until - datetime.timedelta(days=back)).strftime("%Y-%m-%d")
        count = drift_job.daily_count([l for l in drift if isinstance(l.get("hour"), int) and not isinstance(l["hour"], bool)], date)
        if runs is None:
            ran = "not checked"
        else:
            start = int(datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp())
            ran = len({(r["now"] - start) // 3600 for r in runs if isinstance(r.get("now"), int) and not isinstance(r["now"], bool)
                       and start <= r["now"] < start + 86400 and r.get("exit") == 0})
        out.append(dict(count, runs=ran, clean=ran == 24 and count["unexplained"] == 0 and count["not_checked"] == 0))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="were the last N days of the shadow clean?")
    ap.add_argument("--drift-log", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--runs")
    try:
        a = ap.parse_args(argv)
        until = datetime.datetime.strptime(a.until, "%Y-%m-%d").date()
        if not 1 <= a.days <= 366:
            raise ValueError("--days must be 1 to 366")
        got = days(_lines(a.drift_log), _lines(a.runs) if a.runs else None, until, a.days)
    except SystemExit:
        return 2
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as e:
        print(f"{type(e).__name__}: {e}"[:300], file=sys.stderr)
        return 2
    for d in got:
        print(json.dumps(d, sort_keys=True))
    return 0 if all(d["clean"] for d in got) else 1


if __name__ == "__main__":
    raise SystemExit(main())
