#!/usr/bin/env python3
"""pr_link_merged (row 2196): link each MERGED PR to the KV row its TITLE names ('Row N' at the start), so merge_tick can find the row (a merged row PR left its row at stage 2 with pr null).

    python3 tools/pr_link_merged.py --prs FILE [--apply]

--prs FILE is the merged-PR feed of row 2210 (tools/pr_merged_feed.py): ONE json object {"written_at": int, "window_from": int, "prs": [...]}, read ONLY through the shared reader pr_merged_feed.read_list (imported, not copied). read_list refuses (NOT CHECKED rc 2, nothing written) a non-regular file or symlink, an unreadable file, a bare array, a missing or non-integer written_at / window_from, a written_at in the future or more than 2 hours old. "-" (stdin) is NOT CHECKED. Each entry is the Dum-E STATE form: {number, title, merged_at, merge_commit_sha, head_sha, base_ref (main), [body], [head_ref]}. The webhook keys (head.ref, head.sha, merge_commit, headRefName, branch) are not read. A merged PR whose merged_at is BEFORE window_from is not provable: `NOT CHECKED: PR n: row N not linked: merged before window_from`, rc 2; a missing or malformed merged_at is `merged_at not provable`, rc 2. A row named by one PR in the window and one before it is NOT CHECKED, nothing written. This tool never calls GitHub.
ROW OF A MERGED PR (ruling WO-M51602, Q2): it comes from the TITLE, `Row N` at the START, read by the shared tools/row_title.py (row 2247; the mover reads titles the same way: capital R, one space, no blank before it, no leading zero): 'Row 1626 part B2', 'Row 2122: x'. The entry body is used ONLY if the title has no Row N, and then only a `Row N` at the start of the body. The branch is NEVER the source: head_ref is display only and is never read for a row (a branch such as 1626b2-style or team-style names links nothing). After N comes only the end, a plain space (U+0020) or a colon (a newline, CR, TAB or any other whitespace after N names NO row too): 'Row 1' + a non-ASCII digit, letter or sign (Arabic-indic one, e-acute, superscript two, roman one) names NO row (NOT CHECKED, not linked, rc 0), as do 'Row 5x' and 'Rows 5'. A merged PR whose base_ref is not exactly main is NOT CHECKED, not linked, rc 0. N is ASCII digits, at most 18 (smallest reading: a leading zero, 'Row 05', or more than 18 digits is NOT CHECKED, not linked, rc 0; a mid-title 'Row 3' is not at the start and names nothing).
DECIDED: title Row N links row N (stage 2 to 4). Title without a start Row N and a body that starts with Row N links that row. NOT CHECKED (listed `NOT CHECKED: PR n: ... not linked`, rc 0, the rest still link): no Row N anywhere; N with a leading zero or over 18 digits. NOT CHECKED rc 2, NOTHING written in the run (lines on stderr naming the PR and both rows): title and body naming DIFFERENT rows; two different rows in the title ('Row 5 and Row 6', 'Row 5-6', 'Row 5 and 6', 'Row 5.5'); two or more merged PRs on one row when the row holds no PR, or holds a PR that is not one of them AND that PR is in the feed with a title that names another row or none (a row that holds one of its 2+ named merged PRs is already linked: one listed line `PR n: row t already linked (one of PR a, PR b)`, rc 0, nothing written; the window check comes first, then the stage 2 to 4 rule; row 2339: a held PR that is in the feed and whose own title names this row is also already linked, line `PR h: row t already linked (holds PR h, one of PR a, PR b)`; a held PR that is NOT in the feed, older than the window, is one listed line `NOT CHECKED: row t holds PR h, outside the feed window, its title is not read; nothing written for this row`, rc 0, never a pass); a PR number on two rows; a row already linked to a different PR; the KV rows not read or not a dict; a PR list not read, not a list, or with an entry that is not a PR with a whole number; contradicting merged fields (state OPEN with merged_at, state MERGED with merged false or a blank merged_at).
The first stdout line says how many PRs were read and how many are merged. An open or closed-unmerged PR is listed `PR n: not linked: not merged`. Dry by default: `WOULD LINK row N -> PR n` per link, nothing written. --apply writes each link with ONE pr_set.kv_writer write (the guard; the pr field only, no move). Dry and --apply list the same refusals (pinned row, PR number outside 1..99999999). Only rows at engine stage 2 to 4 are linked; a merged PR whose row is missing or at another stage is `NOT CHECKED: PR n: row N ...` and not linked (rc 0). A row already holding the same PR is `PR n: row N already linked (duplicate)` (a no-op, rc 0). Without tools/pr_merged_feed.py (ImportError) the tool says NOT CHECKED rc 2.
rc 2 AFTER some writes: a planned link that pr_set refuses or whose write fails under --apply is `NOT CHECKED ... not linked` and rc 2; the other links still go ahead and stderr names the rows written in this run.
KNOWN GAP (TOCTOU): the stage is checked on the rows read once at the start; pr_set.kv_writer re-reads the row for its compare-and-set but does not re-check the stage. Long titles are echoed cut at 40 characters.
Not run against the live KV, Dum-E or GitHub; the real state-form sample files are not on this box (NOT CHECKED)."""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "engine"))
sys.path.insert(0, str(HERE))
from bifrost import kv_ledger, pr_set  # noqa: E402
import row_title  # noqa: E402
try:
    from pr_merged_feed import NotChecked as FeedNotChecked, read_list  # noqa: E402
    FEED_ABSENT = False
except ModuleNotFoundError as _e:      # row 2196 (c): tools/pr_merged_feed.py is row 2210 (#1032); absent = NOT CHECKED rc 2, no traceback
    if _e.name != "pr_merged_feed":
        raise
    FeedNotChecked, read_list, FEED_ABSENT = Exception, None, True
import datetime  # noqa: E402

ROW_START = re.compile(r"\s*row\s+([0-9]+)(?=[ :]|\Z)", re.I | re.A)      # row 2247: used on the BODY only (the title is read by row_title.py). 'Row N' at the START; the number is followed ONLY by the end, a plain space (U+0020) or a colon (no \\b: a non-ASCII digit or letter after it is not a boundary)
MAX_DIGITS = 18
NAME = "pr-link-merged"
STAGES = (2, 3, 4)
BIFROST_REPO, CLARK_REPO = "insyncalan/bifrost-2.0", "insyncalan/clark"      # row 2407: the two repos of a merged list (--repo names the list's repo)
MAX_SEARCH = 5      # row 2407: pr.search reads per run (a clark row older than the feed window)


def row_repo(r):
    """PURE. Row 2407: the repo a KV row names (its `repo` key, else gh_state.repo), or None. The gh_state writer keeps no repo key for a clark row (gh_state_writer.py:115-119), so None is the clark default."""
    if not isinstance(r, dict):
        return None
    g = r.get("gh_state")
    return r["repo"] if "repo" in r else (g.get("repo") if isinstance(g, dict) else None)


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
MAX_WINDOW = 15 * 86400      # an upper bound on window_from, kept as it was: the feed window was 14 days, since row 2248 it is 3 (a shorter window is inside the bound)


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


def _valid(n):
    return n.isascii() and n.isdigit() and not n.startswith("0") and len(n) <= MAX_DIGITS


def row_of(p):
    """PURE. -> (kind, row, text): kind 'ok' (row = the row text), 'none' (no Row N), 'bad' (a Row N that is not a valid number), 'fatal' (two rows or title and body disagree). The row comes from the TITLE, else the body; never from a branch."""
    title, body = p.get("title"), p.get("body")
    t, kind, why = row_title.read(title)      # row 2247: the ONE shared reader of the Row N of a title (tools/row_title.py, also the mover's)
    if kind == row_title.TWO:
        return "fatal", None, why      # two rows: NOT CHECKED, the whole run writes nothing (as before)
    if kind == row_title.ZERO:
        return "bad", None, "%s (%s)" % (why, _c(title))
    if kind in (row_title.FORM, row_title.BAD):
        return "none", None, "no Row N in the title or body"      # a blank before it, lower case, a gap, another end, not text, too long, a control character: not linked, NOT CHECKED, no body fallback
    bm = ROW_START.match(body) if isinstance(body, str) else None
    if t is not None:
        if bm and bm.group(1) != t:
            return "fatal", None, "the title names row %s, the body names row %s" % (_c(t), _c(bm.group(1)))
    elif bm:
        t = bm.group(1)
    else:
        return "none", None, "no Row N in the title or body"
    if not _valid(t):
        return "bad", None, "the row %s is not 1 to %d digits without a leading zero" % (_c(t), MAX_DIGITS)
    return "ok", t, ""


def is_follow_up(p, t):
    """PURE. Row 2405: True when the title of PR p starts `Row <t> follow-up` and a colon or a space follows. A follow-up of row t never links the row by itself and never counts as a second PR of it."""
    title = p.get("title")
    return isinstance(title, str) and re.match(r"Row %s follow-up[: ]" % re.escape(t), title) is not None


def plan(rows, prs, window_from=None, repo=BIFROST_REPO):
    """PURE. -> (links [(row, pr)], listed [lines], fatal [NOT CHECKED lines]). A fatal line means nothing is to be written. A listed line `NOT CHECKED: PR n: row t not linked: ...` is a link pr_set would refuse (pinned row, PR number outside 1..99999999): the same line in dry and --apply."""
    listed, fatal, by_row, rows_of, uncovered = [], [], {}, {}, {}
    followups = {}      # row 2405: {row: [follow-up PR numbers]}
    skipped = []      # row 2400: a case the linker cannot decide is NOT CHECKED for THOSE rows and PRs only; `fatal` keeps only a feed that is not a feed (the whole run stops)
    for i, x in enumerate(prs):
        if not (isinstance(x, dict) and _ok(x.get("number"))):
            fatal.append("NOT CHECKED: entry %d of the PR list is not a PR with a whole number" % i)
    if fatal:
        return [], listed, fatal, []
    for p in sorted(prs, key=lambda x: x["number"]):
        n = p["number"]
        ms = merged_state(p)
        if ms is None:
            fatal.append("NOT CHECKED: PR %d: the merged fields contradict each other (state %s, merged %s, merged_at %s)" % (n, _c(p.get("state")), _c(p.get("merged")), _c(p.get("merged_at", p.get("mergedAt")))))
            continue
        if not ms:
            listed.append("PR %d: not linked: not merged" % n)
            continue
        if p.get("base_ref") != "main":      # ruling WO-M51602 Q1: a merged PR links only when its base_ref is exactly main
            listed.append("NOT CHECKED: PR %d: base_ref is %s, not main, not linked" % (n, _c(repr(p.get("base_ref")))))
            continue
        kind, t, why = row_of(p)
        if kind == "fatal":
            skipped.append("NOT CHECKED: PR %d: %s" % (n, why))
            continue
        if kind != "ok":
            listed.append("NOT CHECKED: PR %d: %s, not linked" % (n, why))
            continue
        if window_from is not None:
            ma = next((p[k] for k in ("merged_at", "mergedAt") if isinstance(p.get(k), str) and p[k].strip()), None)
            sec = _secs(ma) if ma else None
            if sec is None or sec < window_from:
                if sec is None:
                    listed.append("NOT CHECKED: PR %d: row %s not linked: merged_at not provable" % (n, _c(t)))
                else:
                    listed.append("NOT CHECKED: PR %d: row %s not linked: merged before window_from (%d < %d), the feed does not cover it" % (n, _c(t), sec, window_from))
                uncovered.setdefault(t, []).append(n)
                continue
        if n in by_row.get(t, []):      # the same PR listed twice (paging overlap) is one PR
            continue
        rows_of.setdefault(n, set()).add(t)
        if is_follow_up(p, t):      # row 2405: a follow-up of row t is kept apart from the PRs that link it
            followups.setdefault(t, []).append(n)
            continue
        by_row.setdefault(t, []).append(n)
    for n, ts in sorted(rows_of.items()):
        if len(ts) > 1:
            skipped.append("NOT CHECKED: PR %d names %d rows (%s)" % (n, len(ts), ", ".join("row " + _c(x) for x in sorted(ts, key=lambda s: (len(s), s)))))
            for x in ts:
                by_row[x] = [m for m in by_row.get(x, []) if m != n]      # none of its rows is linked from this PR
                if not by_row[x]:
                    del by_row[x]
    for t, fs in sorted(followups.items(), key=lambda kv: (len(kv[0]), kv[0])):
        fl = ", ".join("PR %d" % x for x in fs)
        if t not in by_row:
            skipped.append("NOT CHECKED: row %s: only follow-up PRs name it (%s), no first PR in the feed, nothing written" % (_c(t), fl))
        elif len(by_row[t]) == 1:
            listed.append("NOTE: row %s: %s %s follow-up of PR %d, not linked (the row's pr is PR %d)" % (_c(t), fl, "is a" if len(fs) == 1 else "are", by_row[t][0], by_row[t][0]))
    links = []
    for t, ns in sorted(by_row.items(), key=lambda kv: (len(kv[0]), kv[0])):
        multi = None
        if len(ns) > 1:
            r0 = rows.get(t)
            held = r0.get("pr") if isinstance(r0, dict) else None
            names = ", ".join("PR %d" % n for n in ns)
            if held is None or t in uncovered:      # no PR held: fatal as before; the window check keeps priority over the already-linked reading (Romanoff WO-M68870)
                skipped.append("NOT CHECKED: row %s: %d merged PRs name it (%s)" % (_c(t), len(ns), names))
                continue
            if _ok(held) and held in ns:
                multi, ns = "one of " + names, [held]      # a row that holds one of its 2+ named merged PRs is already linked (Romanoff WO-M68862); the single-PR stage rule below still applies
            else:
                hp = next((x for x in prs if x.get("number") == held), None) if _ok(held) else None      # row 2339: decide by the held PR itself, from the feed only (no GitHub read)
                if hp is None and _ok(held):      # (c) not in the feed (older than the window): its title is not read; nothing is written for this row, not a pass
                    listed.append("NOT CHECKED: row %s holds PR %d, outside the feed window, its title is not read; nothing written for this row" % (_c(t), held))
                    continue
                if hp is not None and row_of(hp)[:2] == ("ok", t):      # (a) in the feed and its own title names this row: linked; the stage rule below still applies
                    multi, ns = "holds PR %d, one of %s" % (held, names), [held]
                else:      # (b) in the feed and its title names another row or none, or the held value is not a PR number: fatal as before
                    skipped.append("NOT CHECKED: row %s: the row holds PR %s, not one of the PRs that name it (%s)" % (_c(t), _c(repr(held)), names))
                    continue
        if t in uncovered:
            skipped.append("NOT CHECKED: row %s: merged PR %s is not covered by the feed window, so the row cannot be told apart from PR %s" % (_c(t), ", ".join("%d" % x for x in uncovered[t]), ", ".join("%d" % x for x in ns)))
            continue
        n = ns[0]
        r = rows.get(t)
        named = row_repo(r) if isinstance(r, dict) else None
        if isinstance(r, dict) and (named if named is not None else (CLARK_REPO if repo == CLARK_REPO else repo)) != repo:      # row 2407: a PR links only a row of its own repo (a row that names none is the clark default only in a clark list)
            listed.append("NOT CHECKED: PR %d: row %s is a %s row, PR %d is in %s, not linked" % (n, _c(t), _c(named), n, repo))
            continue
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
            listed.append("PR %d: row %s already linked (%s)" % (n, _c(t), multi) if multi else "PR %d: row %s already linked (duplicate)" % (n, _c(t)))
        else:
            skipped.append("NOT CHECKED: PR %d row %s: the row already holds PR %s" % (n, _c(t), _c(repr(have))))
    return links, listed, fatal, skipped


def dume_searcher(repo, t, run=None):
    """The real searcher (row 2407): the Dum-E READ op `pr search` for `Row <t>`, closed and merged, in `repo`. -> the PR rows; raises when the read is not final or not complete (never a partial list). NOT CHECKED live: the reply shape is read from dume_consumer.py:820-834 (detail.prs, detail.complete)."""
    import gh_facts_collect as gfc
    run = run or gfc.run_in_group
    r = run([gfc.dume_bin(), "pr", "search", "--repo", repo, "--state", "closed", "--merged", "true", "--n", "20", "Row %s" % t, "--by", gfc.DUME_BY, "--json"], capture_output=True, text=True, timeout=120)
    try:
        res = json.loads(r.stdout)
    except ValueError:
        raise RuntimeError("the search gave no final answer (rc %s)" % r.returncode) from None
    d = res.get("detail", res) if isinstance(res, dict) else None
    if not isinstance(d, dict) or not isinstance(d.get("prs"), list) or d.get("complete") is not True or res.get("status") not in (None, "done"):
        raise RuntimeError("the search answer is not a complete PR list")
    return d["prs"]


def search_rows(rows, prs, links, repo, searcher):
    """-> (links, listed, skipped). Row 2407: a stage 2 row with pr null of this repo that no PR of the list names (it merged before the feed window) is looked up by ONE search each, at most MAX_SEARCH rows a run, in row order. Exactly one merged PR whose TITLE starts `Row N` links (the rest of the rules are plan()'s); none, or a search that fails or is cut, is NOT CHECKED for that row and never written. The search API gives no base_ref: the PR is taken as merged into main (NOT CHECKED: not read)."""
    named = {row_of(p)[1] for p in prs if isinstance(p, dict) and row_of(p)[0] == "ok"} | {t for t, _n in links}
    cand = []
    for t, r in rows.items():
        if not (isinstance(t, str) and _valid(t) and isinstance(r, dict) and r.get("pr") is None and t not in named):
            continue
        rr = row_repo(r)
        if (rr if rr is not None else (CLARK_REPO if repo == CLARK_REPO else None)) != repo:
            continue
        try:
            if kv_ledger.row_engine_stage(r, t)[0] != 2:
                continue
        except kv_ledger.NotChecked:
            continue
        cand.append(t)
    cand.sort(key=lambda x: (len(x), x))
    new, listed, skipped = [], [], []
    for t in cand[:MAX_SEARCH]:
        try:
            got = searcher(repo, t)
        except Exception as e:
            skipped.append("NOT CHECKED: row %s: the PR search failed (%s), nothing written" % (_c(t), _c(str(e) or type(e).__name__, 120)))
            continue
        hits = [dict(x, base_ref="main") for x in got if isinstance(x, dict) and _ok(x.get("number")) and merged_state(x) is True and row_of({"title": x.get("title")})[:2] == ("ok", t)]
        if not hits:
            listed.append("NOT CHECKED: row %s: no merged PR titled Row %s found by search in %s, not linked" % (_c(t), _c(t), repo))
            continue
        ln, li, fa, sk = plan({t: rows[t]}, hits, None, repo)
        new += ln
        listed += li
        skipped += fa + sk
    if len(cand) > MAX_SEARCH:
        skipped.append("NOT CHECKED: %d row(s) not searched (cap %d a run): %s" % (len(cand) - MAX_SEARCH, MAX_SEARCH, ", ".join(_c(x) for x in cand[MAX_SEARCH:])))
    return new, listed, skipped


def _refused(line):
    return line.startswith("NOT CHECKED") and " not linked: " in line


def main(argv=None, kvl=None, prs=None, searcher=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--repo", default=BIFROST_REPO, choices=(BIFROST_REPO, CLARK_REPO), help="row 2407: the repo of the PR list (a PR links only a row of its own repo)")
    ap.add_argument("--search", action="store_true", help="row 2407: look up a stage 2 row with pr null that no PR of the list names, by one Dum-E pr.search each (at most %d rows a run)" % MAX_SEARCH)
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
        links, listed, fatal, skipped = plan(rows, prs, window_from, a.repo)
        if a.search and not fatal:
            more, more_listed, more_skipped = search_rows(rows, prs, links, a.repo, searcher or dume_searcher)
            links, listed, skipped = links + more, listed + more_listed, skipped + more_skipped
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
        if skipped:
            print("\n".join(skipped), file=sys.stderr)      # stderr as before: the fatal lines are the same lines, only the run goes on
            print("NOT CHECKED: %d row or PR case(s) skipped, never written, never guessed" % len(skipped), file=sys.stderr)
        if any(_refused(l) for l in listed):
            if a.apply:
                print("NOT CHECKED: a planned link was not written; rows written in this run: %s" % (", ".join(_c(x) for x in written) or "none"), file=sys.stderr)
            else:
                print("NOT CHECKED: a planned link would be refused (--apply would not write it)", file=sys.stderr)
            return 2
        if skipped and not links:      # row 2400: rc 2 only when the skipped cases are the only outcome
            return 2
        return 0
    finally:
        if own:
            kvl.close()


if __name__ == "__main__":
    sys.exit(main())
