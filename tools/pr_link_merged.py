#!/usr/bin/env python3
"""pr_link_merged (row 2196): link each MERGED PR to the KV row its head branch (row-N) names, so merge_tick can find the row (a merged row PR left its row at stage 2 with pr null).

    python3 tools/pr_link_merged.py --prs FILE|- [--apply]

--prs FILE is a json PR list (open and merged), the Dum-E pr.list shape or the `gh pr list --json number,title,state,headRefName,mergedAt` shape: [{"number": N, "title": text, "state": "MERGED"|"OPEN"|"CLOSED", "merged_at"|"mergedAt": text|null, "head": {"ref": branch} | "headRefName"|"head_ref"|"branch": branch}]. The branch is read from head.ref, else headRefName, else head_ref, else branch. THE LIST MUST BE COMPLETE: gh pr list stops at 30 and REST pages at 30 (max 100), so a list of exactly 30 or 100 entries is NOT CHECKED (possibly truncated, rc 2). A PR is merged on evidence (state MERGED, merged true, merged_at / mergedAt non-blank text); blank text is not merged; contradicting fields (state OPEN with merged_at, state MERGED with merged false or a blank merged_at) are NOT CHECKED rc 2. An open or closed-unmerged PR is listed `PR n: not linked: not merged` and never written. The first stdout line says how many PRs were read and how many are merged (an empty list says `read 0 PRs, 0 merged`). This tool never calls GitHub; whoever makes the file is the caller's (NOT CHECKED here).
The branch is the key and is matched exactly (row-N, N a whole number without a leading zero, no other character): 'row-12\\n', ' row-12', ROW-12, row-012 name no row. A title that STARTS `Row N` (any case, N without a leading zero; 'Row 05' and a mid-title 'Row 3' name no row) for another row, or a title that starts with Row N and names a second row ('Row 5 and Row 6', 'Row 5-6', 'Row 5 and 6', 'Row 5.5'), is a clash. The same PR number listed twice for one row counts once. A title with no row number does not block.
Dry by default: `WOULD LINK row N -> PR n` per link, nothing written. --apply writes each link with ONE pr_set.kv_writer write (the guard; no other KV write here). Moving a row is not done here. Dry and --apply list the same refusals (pinned row, PR number outside 1..99999999: `NOT CHECKED: PR n: row N not linked: ...`).
Only rows at engine stage 2 to 4 are linked; a merged PR whose row is missing or at another stage is listed `NOT CHECKED: PR n: row N ...` and not linked (rc 0, the rest still link). A row already holding the same PR is `PR n: row N already linked (duplicate)` (a no-op, rc 0; also when the row got that PR between the read and the write).
Fail closed, rc 2 and NOTHING written (lines `NOT CHECKED: ...` on stderr, each naming the row and the PR): a PR list not read, not a list, with exactly 30 or 100 entries, or with an entry that is not a PR with a whole number; contradicting merged fields; a title that disagrees with the branch; a title naming two rows; two merged PRs on one row (pr_link, the open-PR linker, lists that case `not linked` rc 0 instead: this tool is stricter); one PR number on the branches of two rows; a row already linked to a different PR; the KV rows not read or not a dict.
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

BRANCH_ROW = re.compile(r"row-([1-9][0-9]*)")
TITLE_START = re.compile(r"\s*row\s+([1-9][0-9]*)\b", re.I | re.A)
TITLE_MORE = re.compile(r"\s*row\s+[1-9][0-9]*\s*(?:[-\u2013\u2014./,&+]\s*#?[0-9]|(?:and|or)\s+#?[0-9])", re.I | re.A)      # 'Row 5-6', 'Row 5 and 6', 'Row 5.5': a second row without the word Row
TITLE_ANY = re.compile(r"\brow\s+([1-9][0-9]*)\b", re.I | re.A)
NAME = "pr-link-merged"
STAGES = (2, 3, 4)
LIMITS = (30, 100)      # gh pr list --limit default, REST per_page max: a list of exactly this size may be cut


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
    """-> (list | None, why). Distinguishes a file that cannot be read from one that is not a list."""
    try:
        if path == "-":
            data = json.load(sys.stdin)
        else:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
    except (OSError, ValueError) as e:
        return None, "cannot be read (%s)" % type(e).__name__
    return (data, "") if isinstance(data, list) else (None, "is not a list (%s)" % type(data).__name__)


def _ref(p):
    head = p.get("head")
    for v in ((head.get("ref") if isinstance(head, dict) else None), p.get("headRefName"), p.get("head_ref"), p.get("branch")):
        if isinstance(v, str) and v.strip():      # a blank value falls through to the next field
            return v
    return None


def plan(rows, prs):
    """PURE. -> (links [(row, pr)], listed [lines], fatal [NOT CHECKED lines]). A fatal line means nothing is to be written. A listed line `NOT CHECKED: PR n: row t not linked: ...` is a link pr_set would refuse (pinned row, PR number outside 1..99999999): the same line in dry and --apply."""
    listed, fatal, by_row, rows_of = [], [], {}, {}
    for i, x in enumerate(prs):
        if not (isinstance(x, dict) and _ok(x.get("number"))):
            fatal.append("NOT CHECKED: entry %d of the PR list is not a PR with a whole number" % i)
    if fatal:
        return [], listed, fatal
    if len(prs) in LIMITS:
        fatal.append("NOT CHECKED: the PR list holds exactly %d entries (the gh / REST page size): possibly truncated, get the whole list" % len(prs))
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
    why = "was not read"
    if prs is None:
        prs, why = read_prs(a.prs)
    elif not isinstance(prs, list):
        why = "is not a list (%s)" % type(prs).__name__
    if not isinstance(prs, list):
        print("NOT CHECKED: the PR list (--prs %s) %s: nothing linked" % (a.prs, why), file=sys.stderr)
        return 2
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
        links, listed, fatal = plan(rows, prs)
        if fatal:
            print("\n".join(fatal), file=sys.stderr)
            print("NOT CHECKED: nothing written", file=sys.stderr)
            return 2
        out = ["read %d PRs, %d merged" % (len(prs), sum(1 for p in prs if is_merged(p)))]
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
