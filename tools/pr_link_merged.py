#!/usr/bin/env python3
"""pr_link_merged (row 2196): link each MERGED PR to the KV row its head branch (row-N) names, so merge_tick can find the row (a merged row PR left its row at stage 2 with pr null).

    python3 tools/pr_link_merged.py --prs FILE|- [--apply]

--prs FILE is the merged-PR feed of row 2210 (tools/pr_merged_feed.py): ONE json object {"written_at": int, "window_from": int, "prs": [...]}, read through the shared reader pr_merged_feed.read_list (imported, not copied). read_list refuses (NOT CHECKED rc 2, nothing written) a non-regular file or symlink, an unreadable file, a bare array (the old shape), a missing or non-integer written_at / window_from, a written_at in the future or more than 2 hours old. "-" (stdin) is NOT CHECKED: the reader reads a file path. A merged PR whose merged_at is BEFORE window_from is not provable (the feed does not cover it): `NOT CHECKED: PR n: row N not linked: merged before window_from`, rc 2; a merged PR whose merged_at is missing or not exactly YYYY-MM-DDTHH:MM:SSZ is `merged_at not provable`, rc 2. A window_from after written_at or more than 15 days before it, and a written_at in the future or over 2 hours old, are refused for the file and the injected object alike. A row named by one PR in the window and one before it is NOT CHECKED, nothing written. The feed is complete by its writer (complete true, not cut), so the old exact-30/100 truncation guard is gone. Each entry of prs: [{"number": N, "title": text, "state": "MERGED"|"OPEN"|"CLOSED", "merged_at"|"mergedAt": text|null, "head": {"ref": branch} | "headRefName"|"head_ref"|"branch": branch}]. The branch is read from head.ref, else headRefName, else head_ref, else branch. A PR is merged on evidence (state MERGED, merged true, merged_at / mergedAt non-blank text); blank text is not merged; contradicting fields (state OPEN with merged_at, state MERGED with merged false or a blank merged_at) are NOT CHECKED rc 2. An open or closed-unmerged PR is listed `PR n: not linked: not merged` and never written. The first stdout line says how many PRs were read and how many are merged (an empty list says `read 0 PRs, 0 merged`). This tool never calls GitHub; whoever makes the file is the caller's (NOT CHECKED here).
The branch is the key and is matched exactly (row-N, N a whole number without a leading zero, no other character): 'row-12\\n', ' row-12', ROW-12, row-012 name no row. A title that STARTS `Row N` (any case, N without a leading zero; 'Row 05' and a mid-title 'Row 3' name no row) for another row, or a title that starts with Row N and names a second row ('Row 5 and Row 6', 'Row 5-6', 'Row 5 and 6', 'Row 5.5'), is a clash. The same PR number listed twice for one row counts once. A title with no row number does not block.
Dry by default: `WOULD LINK row N -> PR n` per link, nothing written. --apply writes each link with ONE pr_set.kv_writer write (the guard; no other KV write here). Moving a row is not done here. Dry and --apply list the same refusals (pinned row, PR number outside 1..99999999: `NOT CHECKED: PR n: row N not linked: ...`).
Only rows at engine stage 2 to 4 are linked; a merged PR whose row is missing or at another stage is listed `NOT CHECKED: PR n: row N ...` and not linked (rc 0, the rest still link). A row already holding the same PR is `PR n: row N already linked (duplicate)` (a no-op, rc 0; also when the row got that PR between the read and the write).
Fail closed, rc 2 and NOTHING written (lines `NOT CHECKED: ...` on stderr, each naming the row and the PR): a PR list not read, not a list, or with an entry that is not a PR with a whole number; contradicting merged fields; a title that disagrees with the branch; a title naming two rows; two merged PRs on one row (pr_link, the open-PR linker, lists that case `not linked` rc 0 instead: this tool is stricter); one PR number on the branches of two rows; a row already linked to a different PR; the KV rows not read or not a dict.
rc 2 AFTER some writes: a planned link that pr_set refuses or whose write fails under --apply (a lost race 5 times, a read error) is `NOT CHECKED ... not linked` and rc 2; the other links still go ahead and stderr names the rows written in this run.
KNOWN GAP (TOCTOU): the stage is checked on the rows read once at the start; pr_set.kv_writer re-reads the row for its compare-and-set but does not re-check the stage, so a row moved to stage 5 between the read and the write is still linked (the pr field only; no move). Long branches and titles are echoed cut at 40 characters.
Not run against the live KV or GitHub (NOT CHECKED)."""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "engine"))
sys.path.insert(0, str(HERE))
from bifrost import kv_ledger, pr_set  # noqa: E402
try:
    from pr_merged_feed import NotChecked as FeedNotChecked, read_list  # noqa: E402
    FEED_ABSENT = False
except ModuleNotFoundError as _e:      # row 2196 (c): tools/pr_merged_feed.py is row 2210 (#1032); absent = NOT CHECKED rc 2, no traceback
    if _e.name != "pr_merged_feed":
        raise
    FeedNotChecked, read_list, FEED_ABSENT = Exception, None, True
import datetime  # noqa: E402

BRANCH_ROW = re.compile(r"row-([1-9][0-9]*)")
TITLE_START = re.compile(r"\s*row\s+([1-9][0-9]*)\b", re.I | re.A)
TITLE_MORE = re.compile(r"\s*row\s+[1-9][0-9]*\s*(?:[-\u2013\u2014./,&+]\s*#?[0-9]|(?:and|or)\s+#?[0-9])", re.I | re.A)      # 'Row 5-6', 'Row 5 and 6', 'Row 5.5': a second row without the word Row
TITLE_ANY = re.compile(r"\brow\s+([1-9][0-9]*)\b", re.I | re.A)
NAME = "pr-link-merged"
STAGES = (2, 3, 4)


def _ok(n):
    return isinstance(n, int) and not isinstance(n, bool) and n > 0


def _c(s, k=40):
    s = str(s)
    return s if len(s) <= k else s[:k] + "..."


def merged_state(p):
    """-> True (merged), False (not merged) or None (the merged fields contradict each other). Merged evidence: state MERGED, merged true, merged_at / mergedAt non-blank text. Not-merged evidence: state OPEN, merged false, merged_at / mergedAt blank text. State CLOSED alone is neither (a REST merged PR is closed + merged true)."""
    yes, no = [], []
    st = p.get("state")
    if isinstance(st, str):
        u = st.strip().upper()
        if u == "MERGED":
            yes.append("state")
        elif u == "OPEN":
            no.append("state")
    if p.get("merged") is True:
        yes.append("merged")
    elif p.get("merged") is False:
        no.append("merged")
    for k in ("merged_at", "mergedAt"):
        v = p.get(k)
        if isinstance(v, str):
            (yes if v.strip() else no).append(k)
    if yes and no:
        return None
    return bool(yes)


def is_merged(p):
    return merged_state(p) is True


def read_prs(path):
    """-> (feed object | None, why). The shared reader pr_merged_feed.read_list does every check (shape, regular file, ints, age)."""
    if path == "-":
        return None, "cannot be read (stdin is not a feed file)"
    try:
        return read_list(path), ""
    except FeedNotChecked as e:
        return None, "is not a fresh feed: %s" % e


def _secs(s):
    """ISO time text -> integer seconds, or None"""
    try:
        return int(datetime.datetime.strptime(s.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp())
    except (ValueError, AttributeError):
        return None


MAX_AGE = 7200
MAX_WINDOW = 15 * 86400      # the feed window is 14 days; one day of margin


def _window_why(doc, now=None):
    """freshness and window sanity of a feed object, for the file path and the injected one alike"""
    now = int(__import__("time").time()) if now is None else now
    w, wf = doc["written_at"], doc["window_from"]
    if w > now:
        return "has a written_at in the future"
    if now - w > MAX_AGE:
        return "is %d s old (over %d s)" % (now - w, MAX_AGE)
    if wf > w:
        return "has a window_from after its written_at"
    if w - wf > MAX_WINDOW:
        return "has a window_from %d s before its written_at (over %d s)" % (w - wf, MAX_WINDOW)
    return ""


def _doc_why(doc):
    """injected feed object (tests): the same shape the reader returns, checked as hard as the file path"""
    if not isinstance(doc, dict) or not isinstance(doc.get("prs"), list):
        return "is not a feed object with prs (%s)" % type(doc).__name__
    for k in ("written_at", "window_from"):
        if not isinstance(doc.get(k), int) or isinstance(doc.get(k), bool):
            return "has no integer %s" % k
    return _window_why(doc)


def _ref(p):
    head = p.get("head")
    for v in ((head.get("ref") if isinstance(head, dict) else None), p.get("headRefName"), p.get("head_ref"), p.get("branch")):
        if isinstance(v, str) and v.strip():      # a blank value falls through to the next field
            return v
    return None


def plan(rows, prs, window_from=None):
    """PURE. -> (links [(row, pr)], listed [lines], fatal [NOT CHECKED lines]). A fatal line means nothing is to be written. A listed line `NOT CHECKED: PR n: row t not linked: ...` is a link pr_set would refuse (pinned row, PR number outside 1..99999999): the same line in dry and --apply."""
    listed, fatal, by_row, rows_of, uncovered = [], [], {}, {}, {}
    for i, x in enumerate(prs):
        if not (isinstance(x, dict) and _ok(x.get("number"))):
            fatal.append("NOT CHECKED: entry %d of the PR list is not a PR with a whole number" % i)
    if fatal:
        return [], listed, fatal
    for p in sorted(prs, key=lambda x: x["number"]):
        n = p["number"]
        ms = merged_state(p)
        if ms is None:
            fatal.append("NOT CHECKED: PR %d: the merged fields contradict each other (state %s, merged %s, merged_at %s)" % (n, _c(p.get("state")), _c(p.get("merged")), _c(p.get("merged_at", p.get("mergedAt")))))
            continue
        if not ms:
            listed.append("PR %d: not linked: not merged" % n)
            continue
        ref = _ref(p)
        if window_from is not None:
            ma = next((p[k] for k in ("merged_at", "mergedAt") if isinstance(p.get(k), str) and p[k].strip()), None)
            sec = _secs(ma) if ma else None
            bm = BRANCH_ROW.fullmatch(ref) if isinstance(ref, str) else None
            if sec is None or sec < window_from:
                if sec is None:
                    listed.append("NOT CHECKED: PR %d: row %s not linked: merged_at not provable" % (n, _c(_c(ref) if isinstance(ref, str) else "?")))
                else:
                    listed.append("NOT CHECKED: PR %d: row %s not linked: merged before window_from (%d < %d), the feed does not cover it" % (n, _c(_c(ref) if isinstance(ref, str) else "?"), sec, window_from))
                if bm:
                    uncovered.setdefault(bm.group(1), []).append(n)
                continue
        m = BRANCH_ROW.fullmatch(ref) if isinstance(ref, str) else None
        if not m:
            listed.append("PR %d: not linked: no row-N head branch" % n)
            continue
        t = m.group(1)
        title = p.get("title")
        named = []
        if isinstance(title, str) and TITLE_START.match(title):      # the ticket: the title STARTS with Row N
            named = sorted(set(TITLE_ANY.findall(title)), key=lambda s: (len(s), s))
        if len(named) > 1 or (isinstance(title, str) and TITLE_MORE.match(title)):
            fatal.append("NOT CHECKED: PR %d row %s: the title names two rows (%s)" % (n, _c(t), ", ".join(_c(x) for x in named) or _c(title)))
        elif named and named[0] != t:
            fatal.append("NOT CHECKED: PR %d row %s: the title names row %s, the branch names row %s" % (n, _c(t), _c(named[0]), _c(t)))
        if n in by_row.get(t, []):      # the same PR listed twice (paging overlap) is one PR
            continue
        by_row.setdefault(t, []).append(n)
        rows_of.setdefault(n, set()).add(t)
    for n, ts in sorted(rows_of.items()):
        if len(ts) > 1:
            fatal.append("NOT CHECKED: PR %d is on the branches of %d rows (%s)" % (n, len(ts), ", ".join("row " + _c(x) for x in sorted(ts, key=lambda s: (len(s), s)))))
    links = []
    for t, ns in sorted(by_row.items(), key=lambda kv: (len(kv[0]), kv[0])):
        if len(ns) > 1:
            fatal.append("NOT CHECKED: row %s: %d merged PRs name it (%s)" % (_c(t), len(ns), ", ".join("PR %d" % n for n in ns)))
            continue
        if t in uncovered:
            fatal.append("NOT CHECKED: row %s: merged PR %s is not covered by the feed window, so the row cannot be told apart from PR %s" % (_c(t), ", ".join("%d" % x for x in uncovered[t]), ", ".join("%d" % x for x in ns)))
            continue
        n = ns[0]
        r = rows.get(t)
        try:
            st = kv_ledger.row_engine_stage(r, t)[0] if isinstance(r, dict) else None
        except kv_ledger.NotChecked as e:
            listed.append("NOT CHECKED: PR %d: row %s: %s" % (n, _c(t), e))
            continue
        if st not in STAGES:
            listed.append("NOT CHECKED: PR %d: row %s is not at stage 2 to 4 in the KV" % (n, _c(t)))
            continue
        have = r.get("pr")
        if have is None:
            pp = pr_set.plan(r, {"name": "PR_OPENED", "ticket": t, "pr": n}, NAME)
            if pp["new"] is None:
                listed.append("NOT CHECKED: PR %d: row %s not linked: %s" % (n, _c(t), "; ".join(pp["lines"]) or "pr_set refuses it"))
            else:
                links.append((t, n))
        elif have == n and _ok(have):
            listed.append("PR %d: row %s already linked (duplicate)" % (n, _c(t)))
        else:
            fatal.append("NOT CHECKED: PR %d row %s: the row already holds PR %s" % (n, _c(t), _c(repr(have))))
    return links, listed, fatal


def _refused(line):
    return line.startswith("NOT CHECKED") and " not linked: " in line


def main(argv=None, kvl=None, prs=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if FEED_ABSENT:
        print("NOT CHECKED: tools/pr_merged_feed.py is absent (needs #1032): nothing linked", file=sys.stderr)
        return 2
    why = "was not read"
    doc = prs
    if doc is None:
        doc, why = read_prs(a.prs)
    else:
        why = _doc_why(doc)
        doc = None if why else doc
    if doc is None:
        print("NOT CHECKED: the PR list (--prs %s) %s: nothing linked" % (a.prs, why), file=sys.stderr)
        return 2
    if prs is None:
        why = _window_why(doc)
        if why:
            print("NOT CHECKED: the PR list (--prs %s) %s: nothing linked" % (a.prs, why), file=sys.stderr)
            return 2
    prs, window_from = doc["prs"], doc["window_from"]
    own = kvl is None
    if own:
        kvl = kv_ledger.cli_open(NAME)
        if kvl is None:
            return 2
    try:
        try:
            rows = kvl.rows()
            failed = kv_ledger.failed_lines(kvl.failed) if getattr(kvl, "failed", None) else []
            if failed:
                raise kv_ledger.NotChecked("; ".join(failed))
            if not isinstance(rows, dict):
                raise kv_ledger.NotChecked("the rows came back as %s, not a dict" % type(rows).__name__)
        except Exception as e:
            print("NOT CHECKED: KV rows not read (%s): nothing linked" % (str(e) or type(e).__name__), file=sys.stderr)
            return 2
        links, listed, fatal = plan(rows, prs, window_from)
        if fatal:
            print("\n".join(fatal), file=sys.stderr)
            print("NOT CHECKED: nothing written", file=sys.stderr)
            return 2
        out = ["read %d PRs, %d merged (feed written_at %d, window_from %d)" % (len(prs), sum(1 for p in prs if is_merged(p)), doc["written_at"], window_from)]
        written = []
        write = pr_set.kv_writer(kvl, by=NAME, cmd=NAME) if a.apply else None
        for t, n in links:
            if write is None:
                out.append("WOULD LINK row %s -> PR %d" % (_c(t), n))
                continue
            try:
                res = write({"name": "PR_OPENED", "ticket": t, "pr": n})
            except Exception as e:
                res = {"applied": False, "lines": ["the write failed: %s: %s" % (type(e).__name__, _c(e, 200))]}
            if res["applied"]:
                out.append("LINKED row %s -> PR %d" % (_c(t), n))
                written.append(t)
            elif not res["lines"]:      # pr_set read the row again and it already holds this PR (a concurrent write)
                out.append("PR %d: row %s already linked (duplicate)" % (n, _c(t)))
            else:
                listed.append("NOT CHECKED: PR %d: row %s not linked: %s" % (n, _c(t), "; ".join(res["lines"])))
        print("\n".join(out + listed))
        if any(_refused(l) for l in listed):
            if a.apply:
                print("NOT CHECKED: a planned link was not written; rows written in this run: %s" % (", ".join(_c(x) for x in written) or "none"), file=sys.stderr)
            else:
                print("NOT CHECKED: a planned link would be refused (--apply would not write it)", file=sys.stderr)
            return 2
        return 0
    finally:
        if own:
            kvl.close()


if __name__ == "__main__":
    sys.exit(main())
