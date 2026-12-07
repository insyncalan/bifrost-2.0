#!/usr/bin/env python3
"""pr_link_merged (row 2196): link each MERGED PR to the KV row its head branch (row-N) names, so merge_tick can find the row (a merged row PR left its row at stage 2 with pr null).

    python3 tools/pr_link_merged.py --prs FILE|- [--apply]

--prs FILE is the same json PR list pr_link reads (the Dum-E pr.list shape, open and merged): [{"number": N, "title": text, "state": "MERGED"|"OPEN"|"CLOSED", "merged_at": text|null, "head": {"ref": branch}}]. A PR is merged when state is MERGED (any case), merged is true, or merged_at / mergedAt is a non-empty text. An open or closed-unmerged PR is listed `PR n: not linked: not merged` and never written. This tool never calls GitHub; whoever makes the file is the caller's (NOT CHECKED here).
The branch is the key and is matched exactly (row-N, N a whole number without a leading zero, no other character): 'row-12\\n', ' row-12', ROW-12, row-012 name no row. A title that starts `Row N` for another row, or a title that names two rows, is a clash. A title with no row number does not block.
Dry by default: `WOULD LINK row N -> PR n` per link, nothing written. --apply writes each link with ONE pr_set.kv_writer write (the guard; no other KV write here). Moving a row is not done here.
Only rows at engine stage 2 to 4 are linked; a merged PR whose row is missing or at another stage is listed `NOT CHECKED: PR n: row N ...` and not linked (the rest still link). A row already holding the same PR is `PR n: row N already linked` (a no-op, rc 0).
Fail closed, rc 2 and NOTHING written (lines `NOT CHECKED: ...` on stderr, each naming the row and the PR): a PR list not read, not a list, or with an entry that is not a PR with a whole number; a title that disagrees with the branch; a title naming two rows; two merged PRs on one row; a row already linked to a different PR; the KV rows not read.
Not run against the live KV or GitHub (NOT CHECKED)."""
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "engine"))
sys.path.insert(0, str(HERE))
from bifrost import kv_ledger, pr_set  # noqa: E402
import pr_link  # noqa: E402  (read_prs only; pr_link itself is not changed)

BRANCH_ROW = re.compile(r"row-([1-9][0-9]*)")
TITLE_ROW = re.compile(r"\bRow\s+([0-9]+)\b")
NAME = "pr-link-merged"
STAGES = (2, 3, 4)


def _ok(n):
    return isinstance(n, int) and not isinstance(n, bool) and n > 0


def is_merged(p):
    st = p.get("state")
    return (isinstance(st, str) and st.upper() == "MERGED") or p.get("merged") is True or any(isinstance(p.get(k), str) and p.get(k) for k in ("merged_at", "mergedAt"))


def plan(rows, prs):
    """PURE. -> (links [(row, pr)], listed [lines], fatal [NOT CHECKED lines]). A fatal line means nothing is to be written."""
    listed, fatal, by_row = [], [], {}
    for i, x in enumerate(prs):
        if not (isinstance(x, dict) and _ok(x.get("number"))):
            fatal.append("NOT CHECKED: entry %d of the PR list is not a PR with a whole number" % i)
    if fatal:
        return [], listed, fatal
    for p in sorted(prs, key=lambda x: x["number"]):
        n = p["number"]
        if not is_merged(p):
            listed.append("PR %d: not linked: not merged" % n)
            continue
        head = p.get("head")
        ref = head.get("ref") if isinstance(head, dict) else None
        m = BRANCH_ROW.fullmatch(ref) if isinstance(ref, str) else None
        if not m:
            listed.append("PR %d: not linked: no row-N head branch" % n)
            continue
        t = m.group(1)
        title = p.get("title")
        named = sorted(set(TITLE_ROW.findall(title)), key=lambda s: (len(s), s)) if isinstance(title, str) else []
        if len(named) > 1:
            fatal.append("NOT CHECKED: PR %d row %s: the title names two rows (%s)" % (n, t, ", ".join(named)))
        elif named and named[0] != t:
            fatal.append("NOT CHECKED: PR %d row %s: the title names row %s, the branch names row %s" % (n, t, named[0], t))
        by_row.setdefault(t, []).append(n)
    links = []
    for t, ns in sorted(by_row.items(), key=lambda kv: (len(kv[0]), kv[0])):
        if len(ns) > 1:
            fatal.append("NOT CHECKED: row %s: %d merged PRs name it (%s)" % (t, len(ns), ", ".join("PR %d" % n for n in ns)))
            continue
        n = ns[0]
        r = rows.get(t)
        try:
            st = kv_ledger.row_engine_stage(r, t)[0] if isinstance(r, dict) else None
        except kv_ledger.NotChecked as e:
            listed.append("NOT CHECKED: PR %d: row %s: %s" % (n, t, e))
            continue
        if st not in STAGES:
            listed.append("NOT CHECKED: PR %d: row %s is not at stage 2 to 4 in the KV" % (n, t))
            continue
        have = r.get("pr")
        if have is None:
            links.append((t, n))
        elif have == n and _ok(have):
            listed.append("PR %d: row %s already linked" % (n, t))
        else:
            fatal.append("NOT CHECKED: PR %d row %s: the row already holds PR %r" % (n, t, have))
    return links, listed, fatal


def main(argv=None, kvl=None, prs=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if prs is None:
        prs = pr_link.read_prs(a.prs)
    if not isinstance(prs, list):
        print("NOT CHECKED: the PR list was not read (--prs %s): nothing linked" % a.prs, file=sys.stderr)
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
        except Exception as e:
            print("NOT CHECKED: KV rows not read (%s): nothing linked" % (str(e) or type(e).__name__), file=sys.stderr)
            return 2
        links, listed, fatal = plan(rows, prs)
        if fatal:
            print("\n".join(fatal), file=sys.stderr)
            print("NOT CHECKED: nothing written", file=sys.stderr)
            return 2
        out = []
        write = pr_set.kv_writer(kvl, by=NAME, cmd=NAME) if a.apply else None
        for t, n in links:
            if write is None:
                out.append("WOULD LINK row %s -> PR %d" % (t, n))
                continue
            res = write({"name": "PR_OPENED", "ticket": t, "pr": n})
            if res["applied"]:
                out.append("LINKED row %s -> PR %d" % (t, n))
            else:
                listed.append("NOT CHECKED: PR %d: row %s not linked: %s" % (n, t, "; ".join(res["lines"]) or "the write did not happen"))
        print("\n".join(out + listed))
        return 0
    finally:
        if own:
            kvl.close()


if __name__ == "__main__":
    sys.exit(main())
