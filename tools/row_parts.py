#!/usr/bin/env python3
"""row_parts --kv --prs FILE [--prs FILE2] --ticket N [--ticket M ...] [--apply]: record `parts` on a row that has TWO or more merged PRs titled for it (Jarvis WO-M74513), so tools/merged_to_5.py (row 2297 AP4) can move it.

The mover accepts such a row only when every earlier PR is in row['parts'] and the row's pr has the strictly latest merged_at; nothing wrote `parts`. This tool derives it from the merged feed, never from typed numbers: the PRs of the feed
titled `Row <ticket>` in the row's repo (all MERGED, as the feed holds only merged PRs); the row's pr must be one of them with the latest merged_at (else NOT CHECKED: set the row pr with `ledger setpr --replace-merged` first);
parts = the other PRs, joined with any parts already there. One PR only, or parts already set = no change. Only a row at engine stage 2 to 4 is written; the stage, the pr and every other field stay. Dry by default; --apply writes
ONE compare-and-set update through the guard (a fix_log entry names old and new), a lost race is read and planned again (5 tries). Reads the KV and the feeds; never calls GitHub. Exit 0 = done or no change, 2 = anything NOT CHECKED."""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import gh_state_writer, kv_ledger  # noqa: E402
import merged_to_5 as m5  # noqa: E402

NAME = "row-parts"
TRIES = 5


def _lost_race(err):
    return "wrong last sequence" in str(err).lower() or "wronglast" in type(err).__name__.lower()


def plan(t, row, prs):
    """PURE. -> (kind, new row or None, line); kind = write | nochange | not_checked."""
    def nc(why):
        return "not_checked", None, "NOT CHECKED: ticket %s: %s" % (t, why)
    if not isinstance(row, dict):
        return nc("the ticket has no row")
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked as e:
        return nc("the stage is not readable (%s)" % e)
    if st not in (2, 3, 4):
        return nc("the row is at stage %s, parts are recorded at stage 2 to 4 only" % st)
    pr = row.get("pr")
    if type(pr) is not int:
        return nc("the row has no whole-number pr")
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    rec, amb = m5._lookup(prs, pr, t, g)
    if amb:
        return nc(amb)
    if not isinstance(rec, dict):
        return nc("the row pr %s is not in the merged feeds" % pr)
    tr = (rec.get("title_row") or (None,))[0]
    if tr != str(t):
        return nc("PR %s is titled for row %s, not row %s" % (pr, tr, t))
    sames = sorted((r for r in prs.values() if isinstance(r, dict) and (r.get("title_row") or (None,))[0] == str(t) and r.get("repo") == rec.get("repo")), key=lambda r: r["pr"])
    others = [r["pr"] for r in sames if r is not rec]
    if not others:
        return "nochange", None, "ticket %s: no change: PR %s is the only merged PR titled for the row" % (t, pr)
    why = m5._part_why(dict(row, parts=others), rec, sames)
    if why is not None:
        return nc("%s (the row pr is %s): set the row pr to the latest merged PR first (ledger setpr --replace-merged)" % (why, pr))
    old = row.get("parts") if isinstance(row.get("parts"), list) else []
    if any(type(x) is not int for x in old):
        return nc("the parts already on the row are not all whole numbers: %r" % (old,))
    new = sorted(set(old) | set(others))
    if new == sorted(old):
        return "nochange", None, "ticket %s: no change: parts %s are already recorded" % (t, new)
    log = list(row.get("fix_log") or [])
    log.append(dict(cmd=NAME, by=NAME, ts=int(time.time()), reason="parts from the merged feed: the earlier PRs titled for row %s" % t, old=dict(parts=old or None), new=dict(parts=new)))
    return "write", dict(row, parts=new, fix_log=log[-10:]), "ticket %s: parts %s (row pr %s)" % (t, new, pr)


def run(kvl, tickets, prs, apply=False, tries=TRIES):
    """-> (lines, not_checked count, written count). One ticket never stops the others."""
    lines, nc, w = [], 0, 0
    for t in tickets:
        for i in range(tries):
            try:
                got = kvl.get(t)
            except kv_ledger.NotChecked as e:
                lines.append("NOT CHECKED: ticket %s: %s" % (t, e))
                nc += 1
                break
            row, rev = got if got else (None, None)
            kind, new, line = plan(t, row, prs)
            if kind == "not_checked":
                lines.append(line)
                nc += 1
                break
            if kind == "nochange":
                lines.append(line)
                break
            if not apply:
                lines.append("would set " + line)
                break
            try:
                kvl._run(kvl.guard.write(kvl.b, t, new, by=NAME, cmd=NAME, mode="update", last=rev, old=row, reason="parts from the merged feed", log_path=kvl.log_path))
            except Exception as e:      # noqa: BLE001
                if _lost_race(e) and i + 1 < tries:
                    continue
                lines.append("NOT CHECKED: ticket %s: the write failed (%s), not written" % (t, type(e).__name__))
                nc += 1
                break
            lines.append("set " + line)
            w += 1
            break
        else:
            lines.append("NOT CHECKED: ticket %s: the row changed %d times while writing" % (t, tries))
            nc += 1
    return lines, nc, w


def main(argv=None, opener=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs", action="append", help="a merged feed; repeat it for a second repo")
    ap.add_argument("--ticket", action="append", help="a ticket (plain digits); repeat for more")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.prs or not a.ticket or any(not (t.isascii() and t.isdigit() and len(t) <= 18) for t in a.ticket):
        print("usage: --prs FILE and --ticket N (plain digits) are required", file=sys.stderr)
        return 2
    try:
        prs, _wf, _wa = m5._load_many(a.prs)
    except (OSError, ValueError, RecursionError) as e:
        print("NOT CHECKED: PR data %s: %s (nothing written)" % (" ".join(a.prs), e))
        return 2
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        lines, nc, w = run(kvl, a.ticket, prs, apply=a.apply)
    finally:
        kvl.close()
    print("\n".join(lines))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
