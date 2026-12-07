"""stage_events_cutover: AP8 of row 1879, the CUTOVER RUN RECORD (ruling Alan 04-12 20:52: one clean run, no 2-day wait; differences are monitored in prod after go-live).
  python3 stage_events_cutover.py --state ST --out OUT --feed-exit N --feed-log FILE --since EPOCH [--dry]
Run it right AFTER one feed run in mode 'log' (the feed's exit code N, its stdout and stderr in FILE, EPOCH = the clock time just before that run). It writes nothing about the run itself; it only judges it. CLEAN (exit 0) needs ALL of: (1) ST/stage_events.mode says 'log'; (2) the feed exit code is 0; (3) OUT/feed.json is a plain file, parses as an object and was written at or after EPOCH; (4) its not_checked list holds neither 'stage moves not checked' nor a 'log mode refused' line (the feed fell back to dual); (5) FILE has no error line (Traceback, ERROR, error:, Exception) and not the text 'stage moves not checked'; (6) ST/stage_events_cut.json holds a clock time (the first log run marked the cut). Then, unless --dry, ST/stage_events_cutover.json is written {"ts", "feed_exit", "feed_json_mtime", "checks"}.
Exit: 0 clean, 1 not clean (the reasons are listed, nothing written), 2 not checked (usage error, unreadable feed.json or log file).
Not here: the compare job (stage_events_compare.json) is not changed and keeps listing differences for prod monitoring; the 2-day gate of stage_events.mode_gate / cut_ready_report is NOT changed by this tool (it needs Cap's ruling, see the ticket). LIMIT: the live run (tower feed, real KV and real stream) is Jarvis's; tested with temp folders only."""
import json
import os
import sys
import time

try:
    from . import regfile
    from . import stage_events as se
except ImportError:
    import regfile
    import stage_events as se      # the tower copies the modules flat next to each other

RECORD = "stage_events_cutover.json"
ERR_WORDS = ("traceback", "error", "exception")


def judge(state_dir, out_dir, feed_exit, feed_log_text, since, now):
    """-> (exit code, report dict). Pure over the folders it is given; the only write is the record of a clean run (done by run())."""
    rep = {"state": state_dir, "out": out_dir, "checks": {}, "why": []}
    ck = rep["checks"]
    if not se._stamp(since) or not se._stamp(now):
        return 2, dict(rep, why=["NOT CHECKED: no clock time for since or now"])
    try:
        mode = se.mode_of(regfile.read_regular_text(os.path.join(state_dir, "stage_events.mode")))
    except (OSError, ValueError):
        mode = "dual"
    ck["mode_is_log"] = mode == "log"
    ck["feed_exit_0"] = isinstance(feed_exit, int) and not isinstance(feed_exit, bool) and feed_exit == 0
    fj = os.path.join(out_dir, "feed.json")
    feed, mtime = None, None
    try:
        mtime = os.stat(fj).st_mtime
        feed = json.loads(regfile.read_regular_text(fj))
    except (OSError, ValueError) as e:
        return 2, dict(rep, why=["NOT CHECKED: feed.json could not be read: %s" % type(e).__name__])
    if not isinstance(feed, dict):
        return 2, dict(rep, why=["NOT CHECKED: feed.json is not an object"])
    ck["feed_json_fresh"] = mtime >= since
    nc = feed.get("not_checked", [])
    nc = [str(x) for x in nc] if isinstance(nc, list) else [str(nc)]
    ck["feed_json_no_stage_nc"] = not any(se.NC in x or "log mode refused" in x for x in nc)
    low = feed_log_text.lower() if isinstance(feed_log_text, str) else ""
    ck["log_no_error_line"] = not any(w in low for w in ERR_WORDS) and se.NC not in (feed_log_text or "")
    cut, cwhy = se.cut_time(state_dir)
    ck["cut_marked"] = cut is not None
    for name, ok in ck.items():
        if not ok:
            rep["why"].append("not clean: " + name)
    rep["feed_json_mtime"] = mtime
    if rep["why"]:
        return 1, rep
    rep["why"] = ["clean cutover run"]
    return 0, rep


def run(state_dir, out_dir, feed_exit, log_path, since, now, apply=True):
    try:
        text = regfile.read_regular_text(log_path)
    except (OSError, ValueError) as e:
        return 2, {"state": state_dir, "why": ["NOT CHECKED: the feed log could not be read: %s" % type(e).__name__]}
    code, rep = judge(state_dir, out_dir, feed_exit, text, since, now)
    if code == 0 and apply:
        path = os.path.join(state_dir, RECORD)
        try:
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"ts": int(now), "feed_exit": 0, "feed_json_mtime": rep["feed_json_mtime"], "checks": rep["checks"]}, f, sort_keys=True)
            os.replace(tmp, path)
            rep["record"] = path
        except OSError as e:
            return 1, dict(rep, why=["FAILED: the record could not be written: %s" % type(e).__name__])
    elif code == 0:
        rep["why"] = ["dry run: clean, nothing written"]
    return code, rep


def main(argv=None, now=None):
    a = list(sys.argv[1:] if argv is None else argv)

    def opt(n):
        return a[a.index(n) + 1] if n in a and a.index(n) + 1 < len(a) else None
    st, out, fe, lg, sn = opt("--state"), opt("--out"), opt("--feed-exit"), opt("--feed-log"), opt("--since")
    try:
        fe, sn = int(fe), float(sn)
    except (TypeError, ValueError):
        fe = sn = None
    if not (st and out and lg) or fe is None or sn is None:
        print("usage: stage_events_cutover.py --state ST --out OUT --feed-exit N --feed-log FILE --since EPOCH [--dry]")
        return 2
    code, rep = run(st, out, fe, lg, sn, time.time() if now is None else now, apply="--dry" not in a)
    print(json.dumps(rep, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
