#!/usr/bin/env python3
"""merged_catchup (Wanda WO-M74180, 22-12): a row whose PR is MERGED but that never got a READY_FOR_QA event (2396, 2399, 2386, 2387, 2397) cannot leave stage 1 or 2: gh_facts_collect reads stage 2 to 6 only, and exit_tick needs the event. This is the 1/2 -> 3 step of that route; QA (qa_run PASS on the merged head, qa_record 3 -> 4) and merged_to_5 (4 -> 5) are the existing ticks, nothing is moved by hand.

    python3 tools/merged_catchup.py --prs FILE [--prs FILE2 (the clark feed)] [--donechecks DIR] [--read-old N] [--apply]

A row moves only when ALL hold: stage_numbering 2, engine stage 1 or 2; the row `pr` is a whole number; the merged feeds (pr_merged_feed: the bifrost list and, with a second --prs, the clark list, read as merged_to_5 reads them; the row's gh_state repo or else the record titled for the row picks the feed) hold that PR as MERGED, titled `Row <this row>` (row_title), with a 40 lowercase hex head_sha and a repo merged_to_5 knows; line 1 of <donechecks>/<row>.md starts `APPROVE-DONECHECK <first 8 of that head> by Romanoff`. Anything else is a NOT CHECKED line and nothing is written.
The write: the row's gh_state gets {pr, head_sha, repo} from the feed record (facts of the record, never guessed; an existing gh_state head that differs is NOT CHECKED), one same-stage write; then the stage moves to 2 (when at 1) and to 3 with qa_assignee, as exit_tick does. A refusal of the guard is listed as it came.
A row whose pr was REPLACED (dume ledger setpr --replace-merged keeps the old PR's gh_state): gh_state.pr is another whole number and the feeds hold THAT PR as MERGED titled for this row: gh_state is rewritten whole from the new record; every other gh_state mismatch stays NOT CHECKED.
--read-old N (Wanda WO-M85573): a stage 1/2 row whose PR is in none of the feeds (the feeds are a 3 day window, so a PR merged earlier was never caught up) is proved merged by ONE read of its own PR (the way merged_to_5 --read-old does), at most N reads a run (max 20); a row with no repo in gh_state is read in each known repo and counts only where the PR is MERGED and titled `Row <row>`, two such repos are NOT CHECKED. The read record then goes through the same rules (done-check, title, head); a read that fails or shows the PR not merged is NOT CHECKED.
Dry unless --apply. Exit 0 = nothing NOT CHECKED, 2 otherwise."""
import argparse
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import merged_to_5 as m5  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

NAME = "merged-catchup"
NC = "NOT CHECKED: "
DONE_DIR = os.path.expanduser("~/wo/state/donechecks-23-11")
DONE_RE = re.compile(r"\AAPPROVE-DONECHECK ([0-9a-f]{8}) by Romanoff(?: .*)?\Z")
QA_ASSIGNEE = "hawkeye"
MAX_BYTES = 65536
READ_OLD_MAX = 20


def donecheck_head8(row_id, directory):
    """the 8 hex of line 1 of <directory>/<row>.md when it is `APPROVE-DONECHECK <8 hex> by Romanoff ...`, else None (no file, a symlink, unreadable, any other text)"""
    if not isinstance(directory, str) or not re.match(r"[0-9]{1,9}\Z", str(row_id)):
        return None
    path = os.path.join(directory, "%s.md" % row_id)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with open(path, "rb") as f:
            first = f.read(MAX_BYTES).split(b"\n", 1)[0].decode("utf-8").rstrip("\r")
    except (OSError, ValueError):
        return None
    m = DONE_RE.match(first)
    return m.group(1) if m else None


def _replaced_pr(t, g, pr, repo, prs):
    """the OLD PR number when the row pr was replaced (dume ledger setpr --replace-merged leaves the old PR's gh_state on the row): gh_state.pr is a whole number other than the row pr AND the feeds hold that old PR as MERGED titled for this row. Else None: every other mismatch stays NOT CHECKED."""
    old = g.get("pr")
    if not m5.me._pr(old) or old == pr:
        return None
    orepo = g.get("repo") if g.get("repo") not in (None, "") else repo
    rec = prs.get(m5.repo_key(orepo, old)) if isinstance(prs, dict) else None
    if isinstance(rec, dict) and rec.get("state") == "MERGED" and rec.get("pr") == old and rec.get("repo") == orepo and (rec.get("title_row") or (None,))[0] == str(t):
        return old
    return None


def plan_row(t, row, prs, directory):
    """PURE. -> ("candidate", {pr, head, repo, stage}, line) | ("not_checked", None, line) | ("skip", None, None)"""
    if not isinstance(row, dict):
        return "skip", None, None
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked:
        return "skip", None, None
    if st not in (1, 2):
        return "skip", None, None
    pr = row.get("pr")
    if not m5.me._pr(pr):
        return "skip", None, None      # no PR on the row: not this route
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    rec, amb = m5._lookup(prs, pr, t, g) if isinstance(prs, dict) else (None, None)      # the bifrost and the clark feeds: the row's gh_state repo, else the record titled for the row, decides
    if amb:
        return "not_checked", None, NC + "ticket %s: %s, nothing moved" % (t, amb)
    if not isinstance(rec, dict) or rec.get("state") != "MERGED":
        return "skip", None, None
    tr = (rec.get("title_row") or (None,))[0]
    if tr != str(t):
        return "not_checked", None, NC + "ticket %s: PR %s is MERGED with the title Row %s, not Row %s, nothing moved" % (t, pr, tr, t)
    head = m5._head(rec.get("head_sha"))
    repo = rec.get("repo")
    if head is None or repo not in m5.KNOWN_REPOS:
        return "not_checked", None, NC + "ticket %s: the MERGED record of PR %s has no usable head_sha (40 lowercase hex) or repo, nothing moved" % (t, pr)
    replaced = _replaced_pr(t, g, pr, repo, prs)
    if not replaced and (g.get("head_sha") not in (None, head) or g.get("pr") not in (None, pr) or g.get("repo") not in (None, repo)):
        return "not_checked", None, NC + "ticket %s: the row gh_state (pr %r, head %r) is not PR %s merged on %s, nothing moved" % (t, g.get("pr"), g.get("head_sha"), pr, head[:8])
    h8 = donecheck_head8(t, directory)
    if h8 is None:
        return "not_checked", None, NC + "ticket %s: no `APPROVE-DONECHECK <head8> by Romanoff` line for the row, nothing moved" % t
    if h8 != head[:8]:
        return "not_checked", None, NC + "ticket %s: the done-check is signed for %s, the PR merged on %s, nothing moved" % (t, h8, head[:8])
    return "candidate", {"pr": pr, "head": head, "repo": repo, "stage": st, "replaced": replaced}, "ticket %s: stage %d -> 3, PR %s MERGED on %s, done-check signed%s" % (t, st, pr, head[:8], ", gh_state of the replaced PR %s rewritten" % replaced if replaced else "")


def _read_one(getter, pr, repo):
    """-> the PR dict of one read when it shows PR `pr` merged (merged true, merged_at text), else None"""
    d = m5.gh_facts.detail_of(getter(pr, repo))      # the real client answers the dume envelope
    p = d.get("pr") if isinstance(d, dict) and isinstance(d.get("pr"), dict) else None
    if p is None or p.get("number") != pr or p.get("merged") is not True or not isinstance(p.get("merged_at"), str):
        return None
    return p


def read_missing(rows, prs, getter, cap):
    """Wanda WO-M85573. -> (records, NOT CHECKED lines): for each row at engine stage 1 or 2 whose pr is a whole number and is in none of the feeds, ONE read of the PR per repo (the gh_state repo when it names a known one, else every known repo; at most cap reads a run). A record has the shape of the feed's (state MERGED, pr, head_sha, repo, title_row, by_read); with no repo on the row it counts only where the PR is titled Row <row>"""
    got, lines, reads = {}, [], 0
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        if not isinstance(r, dict):
            continue
        try:
            if kv_ledger.row_engine_stage(r, t)[0] not in (1, 2):
                continue
        except kv_ledger.NotChecked:
            continue
        pr = r.get("pr")
        g = r.get("gh_state") if isinstance(r.get("gh_state"), dict) else {}
        if not m5.me._pr(pr):
            continue
        known = g.get("repo") in m5.KNOWN_REPOS
        repos = [g["repo"]] if known else list(m5.KNOWN_REPOS)
        if g.get("repo") not in (None, "") and not known:
            continue      # a repo this tool does not know: plan_row says so
        rec, _amb = m5._lookup(prs, pr, t, g) if isinstance(prs, dict) else (None, None)
        if rec is not None or any(m5.repo_key(x, pr) in got for x in repos):
            continue
        hits = []
        for repo in repos:
            if reads >= cap:
                lines.append("NOT CHECKED: ticket %s: PR %s is not in the merged feeds and was not read (at most %d per-PR reads a run)" % (t, pr, cap))
                hits = None
                break
            reads += 1
            try:
                p = _read_one(getter, pr, repo)
            except Exception as e:      # noqa: BLE001
                lines.append("NOT CHECKED: ticket %s: the read of PR %s in %s failed (%s)" % (t, pr, repo, type(e).__name__))
                hits = None
                break
            if p is None:
                continue
            tr = m5.title_row(p.get("title"))
            if not known and (tr or (None,))[0] != str(t):
                continue      # no repo on the row: only the PR titled for this row counts
            hits.append((repo, p, tr))
        if hits is None:
            continue
        if not hits:
            lines.append("NOT CHECKED: ticket %s: the read of PR %s did not show it merged%s" % (t, pr, "" if known else " and titled Row %s in any known repo" % t))
        elif len(hits) > 1:
            lines.append("NOT CHECKED: ticket %s: PR %s is merged in both %s and is titled Row %s in each, ambiguous, nothing moved" % (t, pr, " and ".join(h[0] for h in hits), t))
        else:
            repo, p, tr = hits[0]
            got[m5.repo_key(repo, pr)] = {"state": "MERGED", "pr": pr, "head_sha": p.get("head_sha"), "merged_at": p["merged_at"], "merge_sha": p.get("merge_commit_sha"), "repo": repo, "checks": None, "title_row": tr, "by_read": True}
    return got, lines


def run(kvl, prs, directory=DONE_DIR, apply=False, out=print):
    """-> (moved, not_checked count). One row at a time; a refusal of a write is a NOT CHECKED line and the next row goes on."""
    moved = nc = 0
    for t in sorted(kvl.rows(), key=lambda x: (len(str(x)), str(x))):
        got = kvl.get(t)
        if got is None:
            continue
        kind, c, line = plan_row(t, got[0], prs, directory)
        if kind == "skip":
            continue
        if kind == "not_checked":
            nc += 1
            out(line)
            continue
        if apply is not True:
            out("WOULD MOVE " + line)
            continue
        row, rev = got
        try:
            gs = {"pr": c["pr"], "head_sha": c["head"], "repo": c["repo"]} if c.get("replaced") else dict(row.get("gh_state") or {}, pr=c["pr"], head_sha=c["head"], repo=c["repo"])      # a replaced PR: the old PR's checks and head are not the new PR's, so the whole gh_state is the new record's
            rev = kvl.write_row(t, dict(row, gh_state=gs), rev, row, NAME, "merged PR, no READY_FOR_QA: gh_state from the merged feed", by=NAME)
            if c["stage"] == 1:
                r = kvl.move(t, "2", cmd=NAME, reason="merged PR, no READY_FOR_QA", apply=True, if_rev=rev, fields=None)
                rev = r.get("rev", rev) if isinstance(r, dict) else rev
                got = kvl.get(t)
                rev = got[1] if got else rev
            r = kvl.move(t, "3", cmd=NAME, reason="merged PR %s + signed done-check, no READY_FOR_QA" % c["pr"], apply=True, if_rev=rev, fields={"qa_assignee": QA_ASSIGNEE})
        except Exception as e:      # noqa: BLE001  (NotChecked, Refused, the guard's refusal: listed as it came)
            nc += 1
            out(NC + "ticket %s: the write was refused or failed (%s: %s), stopped here" % (t, type(e).__name__, str(e)[:200]))
            continue
        if not (isinstance(r, dict) and r.get("applied")):
            nc += 1
            out(NC + "ticket %s: the move to 3 was not applied, stopped here" % t)
            continue
        moved += 1
        out("MOVED " + line)
    return moved, nc


def main(argv=None, opener=None, out=print, reader=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs", action="append", required=True)
    ap.add_argument("--donechecks", default=DONE_DIR)
    ap.add_argument("--read-old", type=int, default=0, metavar="N", help="a stage 1/2 row whose PR is in no feed is proved merged by one read of its own PR, at most N reads a run (0 = off, max %d); read only" % READ_OLD_MAX)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not 0 <= a.read_old <= READ_OLD_MAX:
        ap.error("--read-old N is 1 to %d" % READ_OLD_MAX)
    try:
        prs, _wf, _w = m5._load_many(a.prs)
    except (OSError, ValueError) as e:
        out(NC + "the merged feed is not read (%s), nothing moved" % str(e)[:200])
        return 2
    if opener is None:
        opener = m5.cli_open_for_write if a.apply else kv_ledger.cli_open
    kvl = opener(NAME)
    if kvl is None:
        return 2
    try:
        extra = 0
        if a.read_old:
            if reader is None:
                import gh_facts_collect as gfc      # lazy: only this option needs the Dum-E client
                clients = {}
                reader = lambda n, repo: clients.setdefault(repo, gfc.DumeClient(repo=repo)).pr(n)      # noqa: E731
            more, lines = read_missing(kvl.rows(), prs, reader, a.read_old)
            prs.update(more)
            for ln in lines:
                out(ln)
            extra = len(lines)
        moved, nc = run(kvl, prs, a.donechecks, a.apply, out)
        nc += extra
    finally:
        kvl.close()
    out("merged_catchup: %d moved, %d NOT CHECKED" % (moved, nc))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
