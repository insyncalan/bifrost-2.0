"""P11 / P9b: were the last N days of the shadow clean? Reads two files, writes nothing, calls nothing.

  python3 engine/tools/clean_days_check.py --drift-log DRIFT.jsonl --until YYYY-MM-DD [--days 7] [--runs RUNS.jsonl] [--a1]

DRIFT.jsonl: the drift log of the hourly script (bifrost/hourly.py, bifrost/drift_job.py): one line a difference ({"hour", "explained"}) or a read that
failed ({"hour", "line": "NOT CHECKED ..."}). RUNS.jsonl: one JSON line a run of the clock, with "now" (seconds) and "exit" (the line bifrost/tick.py
prints; any clock line with those two keys). Days are Dubai days, the last one is --until.
A day is clean when: every one of its 24 hours has a run and every run of the hour has exit 0 (a failed run is not made good by a second run of the same
hour: it is read by a person), no difference is unexplained, and no read failed. A clean hour writes no drift line and neither does a clock that is off, so
without --runs no day is clean: its runs are "not checked".
A line that cannot be counted is never skipped: a drift line whose "hour" is not a whole number or whose "explained" is not true or false, and a run line
whose "now" is not a whole number, are exit 2.
Prints one JSON line a day ({"date", "diffs", "unexplained", "not_checked", "runs", "clean"}), oldest first. Exit 0 every day clean, 1 not, 2 a file or an
argument cannot be read (no day is printed)."""
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bifrost import drift_job, logrotate  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def _lines(path):
    got = [json.loads(x) for x in logrotate.read_lines(path)]      # the current file and every rotated one (P9b-07)
    if any(not isinstance(x, dict) for x in got):
        raise ValueError(f"{path}: a line is not a JSON object")
    return got


def _whole(x):
    return type(x) is int


def days(drift, runs, until, n=7):
    """-> the N days ending at `until` (a date), oldest first. `runs` None = not given. ValueError: a line that cannot be counted."""
    if any(not _whole(l.get("hour")) or type(l.get("explained", False)) is not bool for l in drift):
        raise ValueError("the drift log has a line whose hour is not a whole number or whose explained is not true or false")
    if any(not _whole(r.get("now")) for r in runs or []):
        raise ValueError("the run lines have a line whose now is not a whole number")
    out = []
    for back in range(n - 1, -1, -1):
        date = (until - datetime.timedelta(days=back)).strftime("%Y-%m-%d")
        count = drift_job.daily_count(drift, date)
        if runs is None:
            ran = "not checked"
        else:
            start = int(datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp())
            today = [((r["now"] - start) // 3600, _whole(r.get("exit")) and r["exit"] == 0) for r in runs if start <= r["now"] < start + 86400]
            ran = len({h for h, ok in today if ok} - {h for h, ok in today if not ok})
        out.append(dict(count, runs=ran, clean=ran == 24 and count["unexplained"] == 0 and count["not_checked"] == 0))
    return out


def a1_last_24_runs(drift, runs):
    """A1 pass rule (owner ruling 27-11 ~22:50): the last 24 CONSECUTIVE hourly runs with zero unexplained diffs. The drift lines carry "hour" (epoch hour), no run id, so a run is
    an hour of the clock's run lines (`runs`: now, exit; two runs of one hour are one run). A clean hour writes no drift line: runs None = NOT CHECKED.
    Window = 24 CONSECUTIVE epoch hours ending at the latest run hour; an hour with no run = FAIL, reason 'gap: no run in hour N' (fewer than 24 run hours in total = NOT ENOUGH RUNS); drift lines of those hours are counted (a line with no "explained" is unexplained).
    -> {"verdict": PASS | FAIL | NOT ENOUGH RUNS | NOT CHECKED, "runs", "diffs", "unexplained", "not_checked", "failed_runs"}. ValueError: a line that cannot be counted."""
    if any(not _whole(l.get("hour")) or type(l.get("explained", False)) is not bool for l in drift):
        raise ValueError("the drift log has a line whose hour is not a whole number or whose explained is not true or false")
    if any(not _whole(r.get("now")) for r in runs or []):
        raise ValueError("the run lines have a line whose now is not a whole number")
    out = {"runs": 0, "diffs": 0, "unexplained": 0, "not_checked": 0, "failed_runs": 0}
    if runs is None:
        return dict(out, verdict="NOT CHECKED")
    ok, bad = {r["now"] // 3600 for r in runs if _whole(r.get("exit")) and r["exit"] == 0}, {r["now"] // 3600 for r in runs if not (_whole(r.get("exit")) and r["exit"] == 0)}
    have = ok | bad
    if len(have) < 24:
        out["runs"] = len(have)
        return dict(out, verdict="NOT ENOUGH RUNS")
    window = list(range(max(have) - 23, max(have) + 1))
    out["runs"] = len(have & set(window))
    gaps = [h for h in window if h not in have]
    if gaps:
        return dict(out, verdict="FAIL", reason=f"gap: no run in hour {gaps[0]}")
    inside = [l for l in drift if window[0] <= l["hour"] <= window[-1]]
    diffs = [l for l in inside if "line" not in l]
    out.update(diffs=len(diffs), unexplained=len([l for l in diffs if not l.get("explained")]), not_checked=len(inside) - len(diffs), failed_runs=len(bad & set(window)))
    if out["unexplained"] or out["failed_runs"]:
        return dict(out, verdict="FAIL")      # a FAIL wins over a NOT CHECKED line: a read that failed must not hide a proven diff
    return dict(out, verdict="NOT CHECKED" if out["not_checked"] else "PASS")


def main(argv=None):
    ap = argparse.ArgumentParser(description="were the last N days of the shadow clean?")
    ap.add_argument("--drift-log", required=True)
    ap.add_argument("--until", required=True)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--runs")
    ap.add_argument("--a1", action="store_true", help="also print one line: the A1 rule (last 24 hourly runs, zero unexplained diffs); the 7-day verdict and exit are unchanged")
    try:
        a = ap.parse_args(argv)
        until = datetime.datetime.strptime(a.until, "%Y-%m-%d").date()
        if not 1 <= a.days <= 366:
            raise ValueError("--days must be 1 to 366")
        drift_lines, run_lines = _lines(a.drift_log), _lines(a.runs) if a.runs else None
        got = days(drift_lines, run_lines, until, a.days)
        a1 = a1_last_24_runs(drift_lines, run_lines) if a.a1 else None
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as e:
        print(f"{type(e).__name__}: {e}"[:300], file=sys.stderr)
        return 2
    for d in got:
        print(json.dumps(d, sort_keys=True))
    if a1 is not None:
        print(json.dumps({"a1_last_24_runs": a1}, sort_keys=True))
    return 0 if all(d["clean"] for d in got) else 1


if __name__ == "__main__":
    raise SystemExit(main())
