"""stage_events_cleanup: AP10 of row 1879, the END of the migration: delete the three old state files of the feed (movements.jsonl, prev.json, snapshots/) 14 days after the cut, and not a day before.
  python3 stage_events_cleanup.py --state ST (--dry | --apply)
The cut time is the one the feed wrote on its first run in mode 'log' (stage_events.cut_mark, ST/stage_events_cut.json). Refused (exit 1): the mode file does not say 'log' now (the flag went back: no cut), or fewer than 14 days since the cut. NOT CHECKED (exit 2): no cut file, an unreadable one, a usage error. --dry lists what would go and deletes nothing. --apply deletes exactly: ST/movements.jsonl, ST/prev.json, the files of ST/snapshots/ and that folder when empty; nothing else (never OUT/, never stage_events_compare.json, never the mode or the cut file), and a path that is not a plain file is left alone and reported.
Exit: 0 done (or dry), 1 refused or a delete failed, 2 not checked. LIMIT: the clock is the caller's `now` (time.time()); tested with temp folders only."""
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

OLD = ("movements.jsonl", "prev.json")


def targets(state_dir):
    """-> the plain files that would go: the two old files and the files of snapshots/ (sorted)."""
    out = [os.path.join(state_dir, n) for n in OLD if os.path.isfile(os.path.join(state_dir, n)) and not os.path.islink(os.path.join(state_dir, n))]
    sd = os.path.join(state_dir, "snapshots")
    if os.path.isdir(sd) and not os.path.islink(sd):
        out += [os.path.join(sd, n) for n in sorted(os.listdir(sd)) if os.path.isfile(os.path.join(sd, n)) and not os.path.islink(os.path.join(sd, n))]
    return out


def run(state_dir, now, apply=False):
    """-> (exit code, report dict)."""
    rep = {"state": state_dir, "apply": bool(apply)}
    if not se._stamp(now):
        return 2, dict(rep, why="NOT CHECKED: no clock time")
    try:
        mode = se.mode_of(regfile.read_regular_text(os.path.join(state_dir, "stage_events.mode")))      # opened once: a FIFO is not read, never a hang
    except (OSError, ValueError):
        mode = "dual"
    if mode != "log":
        return 1, dict(rep, why="REFUSED: the mode is %s, not log: there is no cut and the old files stay" % mode)
    cut, why = se.cut_time(state_dir)
    if cut is None:
        return 2, dict(rep, why="NOT CHECKED: " + why)
    rep["cut"] = cut
    if not se.old_files_deletable(cut, now):
        left = se.KEEP_DAYS * 86400 - (now - cut)
        return 1, dict(rep, why="REFUSED: %d days are kept after the cut; %.1f days to go" % (se.KEEP_DAYS, left / 86400.0))
    files = targets(state_dir)
    rep["files"] = [os.path.relpath(p, state_dir) for p in files]
    if not apply:
        return 0, dict(rep, why="dry run: nothing deleted")
    failed = []
    for p in files:
        try:
            os.remove(p)
        except OSError as e:
            failed.append("%s: %s" % (os.path.relpath(p, state_dir), type(e).__name__))
    sd = os.path.join(state_dir, "snapshots")
    try:
        if os.path.isdir(sd) and not os.listdir(sd):
            os.rmdir(sd)
    except OSError as e:
        failed.append("snapshots: %s" % type(e).__name__)
    if failed:
        return 1, dict(rep, why="FAILED: " + "; ".join(failed), failed=failed)
    return 0, dict(rep, why="done")


def main(argv=None, now=None):
    a = list(sys.argv[1:] if argv is None else argv)
    mode = [m for m in ("--dry", "--apply") if m in a]
    st = a[a.index("--state") + 1] if "--state" in a and a.index("--state") + 1 < len(a) else None
    if len(mode) != 1 or not st:
        print("usage: stage_events_cleanup.py --state ST (--dry | --apply)")
        return 2
    code, rep = run(st, time.time() if now is None else now, apply=(mode[0] == "--apply"))
    print(json.dumps(rep, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
