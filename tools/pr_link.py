#!/usr/bin/env python3
"""pr_link (row 2141): link each open PR to the KV row its head branch (row-N) names, so live_gates_run / gh_facts_collect can find the row ('no KV row has this PR' came from stage-2 rows holding pr null).

    python3 tools/pr_link.py --prs FILE|- [--apply]

--prs FILE is a json list of open PRs [{"number": N, "title": text, "head": {"ref": branch}}] (the Dum-E pr.list shape; `head.ref` is the branch; only the branch row-N names a row, the title is not read: gh_facts_collect later wants `Row N` in the title itself); '-' reads it from stdin. Whoever makes that file is the caller's (NOT CHECKED here).
Dry by default: one line `WOULD LINK row N -> PR n` per link, nothing written. --apply writes each link with ONE pr_set.kv_writer write (keep the first: a row that already has a PR is refused and listed).
Only rows at engine stage 2 to 4 are linked (the range gh_facts_collect.ticket_for_pr reads); a PR whose row is not there, a PR that names no row, and a row with two open PRs are listed `PR n: not linked: <reason>` and never written.
Lines: LINKED row N -> PR n | WOULD LINK row N -> PR n | PR n: not linked: <reason>. Exit 0 = done (listed PRs included), 2 = anything NOT CHECKED (open PRs not read, KV rows not read): nothing is written then.
LIMIT: the row holds the PR NUMBER only, so a list that mixes two repos must not hold the same number twice (NOT CHECKED here); the live guard (tower ledger_guard.py, read by the tower operator, not run) requires only a non-empty writer id and compare-and-set on the revision, so by=pr-link needs no registry line to write (the fake guard of the tests accepts any name); not run against the live KV or GitHub (NOT CHECKED); the cron line and who writes the --prs file are not part of this tool."""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "engine"))
sys.path.insert(0, str(HERE))
from bifrost import gh_state_writer, kv_ledger, pr_set  # noqa: E402
BRANCH_ROW = re.compile(r"^row-([0-9]+)\Z", re.ASCII)

NAME = "pr-link"
STAGES = (2, 3, 4)


def _ok(n):
    return isinstance(n, int) and not isinstance(n, bool) and n > 0


def read_prs(path):
    """-> the list of PRs, or None when it cannot be read as a list of objects."""
    try:
        if path == "-":
            data = json.load(sys.stdin)
        else:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def _sha_of(p):
    """the PR's head sha (Dum-E state form head_sha, webhook form head.sha): 40 lowercase hex or None."""
    head = p.get("head")
    v = p.get("head_sha") or (head.get("sha") if isinstance(head, dict) else None)
    return v if isinstance(v, str) and re.match(r"\A[0-9a-f]{40}\Z", v) else None


def _may_record(r, sha, updated_at):
    """PR 1397 change 1: a listed head is written only when the row has no recorded head_sha yet, or when it is provably newer (the list's updated_at is later than the recorded gh_state.head_time). The same head is a no-op (the writer plans no change). No ordering information = keep the recorded head and its checks; the list never overwrites checks."""
    g = r.get("gh_state") if isinstance(r.get("gh_state"), dict) else {}
    old = g.get("head_sha")
    if not old or old == sha:
        return True
    ot, nt = g.get("head_time"), updated_at
    return isinstance(ot, str) and isinstance(nt, str) and nt > ot      # ISO-8601 UTC strings compare in time order


def plan(rows, prs, heads=None):
    """-> (links [(row, pr)], listed [lines]) PURE. `heads` (a list, optional): gets (row, pr, head_sha or None) for each row that ALREADY has this PR (the gh_state head step, main()). A link is listed only when pr_set.plan would write it (same refusal text as --apply); raises kv_ledger.NotChecked for a named row without stage_numbering 2 or with a bad stage."""
    by_row, listed = {}, []
    for i, x in enumerate(prs):
        if not (isinstance(x, dict) and _ok(x.get("number"))):
            listed.append("entry %d of the PR list: not linked: not a PR with a whole number" % i)
    for p in sorted((x for x in prs if isinstance(x, dict) and _ok(x.get("number"))), key=lambda x: x["number"]):
        head = p.get("head")
        ref = head.get("ref") if isinstance(head, dict) else (p.get("head_ref") or p.get("branch"))
        m = BRANCH_ROW.match(ref) if isinstance(ref, str) else None
        t = m.group(1) if m else None
        if t is None:
            listed.append("PR %d: not linked: no row-N head branch" % p["number"])
        else:
            by_row.setdefault(t, []).append(p["number"])
    sha = {x["number"]: _sha_of(x) for x in prs if isinstance(x, dict) and _ok(x.get("number"))}
    upd = {x["number"]: x.get("updated_at") for x in prs if isinstance(x, dict) and _ok(x.get("number"))}
    links, bad = [], []
    for t, ns in sorted(by_row.items(), key=lambda kv: (len(kv[0]), kv[0])):
        r = rows.get(t)
        try:
            st = kv_ledger.row_engine_stage(r, t)[0] if isinstance(r, dict) else None
        except kv_ledger.NotChecked as e:
            bad.append(str(e))
            continue
        if st not in STAGES:
            listed += ["PR %d: not linked: row %s is not at stage 2 to 4 in the KV" % (n, t) for n in ns]
        elif len(ns) > 1:
            listed.append("row %s: not linked: %d open PRs name it (%s)" % (t, len(ns), ", ".join(str(n) for n in ns)))
        else:
            p = pr_set.plan(r, {"name": "PR_OPENED", "ticket": t, "pr": ns[0]}, NAME)
            if p["result"] == "set":
                links.append((t, ns[0]))
            elif p["result"] == "unchanged":
                listed.append("PR %d: not linked: row %s already has PR %d" % (ns[0], t, ns[0]))
                if heads is not None and not r.get("pin") and _may_record(r, sha.get(ns[0]), upd.get(ns[0])):
                    heads.append((t, ns[0], sha.get(ns[0])))
            else:
                listed.append("PR %d: not linked: %s" % (ns[0], "; ".join(p["lines"])))
    if bad:
        raise kv_ledger.NotChecked("; ".join(bad))
    return links, listed


def record_heads(kvl, heads, apply, err=None):
    """row (the exit tick reads gh_state.head_sha, tools/exit_tick_kv.py:69): a row that already has its PR gets gh_state {pr, head_sha, repo} through gh_state_writer.write_gh_state (the writer of tools/gh_state_write.py; compare-and-set on the row revision, as the link). Once per head: the same head is 'no change' and writes nothing; a new head replaces the old (the writer drops what was recorded for the old head). No head sha in the list = one line, nothing written. -> lines."""
    out = []
    for t, n, sha in heads:
        if sha is None:      # a list without shas (an old feed file): said on stderr so the stdout lines stay as they were
            print("row %s: head not recorded: the PR list has no head sha for PR %d" % (t, n), file=err or sys.stderr)
            continue
        try:
            r = gh_state_writer.write_gh_state(kvl, t, {"pr": n, "head_sha": sha, "repo": gh_state_writer.BIFROST_REPO}, by=NAME, cmd=NAME, reason="PR %d head %s: gh_state from the open PR list" % (n, sha[:8]), apply=apply)
        except Exception as e:
            out.append("row %s: head not recorded: %s" % (t, str(e) or type(e).__name__))
            continue
        if r["refused"]:
            out.append("row %s: head not recorded: %s" % (t, "; ".join(r["notes"])))
        elif r["applied"]:
            out.append("RECORDED head row %s PR %d %s" % (t, n, sha[:8]))
        elif r["changed"]:
            out.append("WOULD RECORD head row %s PR %d %s" % (t, n, sha[:8]))
    return out


def main(argv=None, kvl=None, prs=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--prs", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if prs is None:
        prs = read_prs(a.prs)
    if not isinstance(prs, list):
        print("NOT CHECKED: the open PRs were not read (--prs %s): nothing linked" % a.prs, file=sys.stderr)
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
        try:
            heads = []
            links, listed = plan(rows, prs, heads)
        except kv_ledger.NotChecked as e:
            print("NOT CHECKED: %s: nothing linked" % e, file=sys.stderr)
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
                listed.append("PR %d: not linked: %s" % (n, "; ".join(res["lines"]) or "the write did not happen"))
        out += record_heads(kvl, heads, a.apply)
        print("\n".join(out + listed))
        return 0
    finally:
        if own:
            kvl.close()


if __name__ == "__main__":
    sys.exit(main())
