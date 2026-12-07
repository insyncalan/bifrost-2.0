#!/usr/bin/env python3
"""merged_gh_state (row 2250): write gh_state (pr, head_sha, merged_at, merge_sha) on a stage 2 row whose pr the linker set to a MERGED PR, so tools/merged_to_5.py can read it.

    python3 tools/merged_gh_state.py --kv --prs FILE [--apply]

AP1, who writes gh_state on origin/main 4a2c30fc (read, not guessed):
  - the ONLY writer is engine/bifrost/gh_state_writer.py write_gh_state (:184, plan :132, patch :71); its CLI is tools/gh_state_write.py (main :43, lines :15) with --kv --facts FILE {ticket: {pr, merged_at, head_sha, merge_sha, checks}}.
  - the facts come from tools/gh_facts_collect.py, which reads OPEN PRs only; no cron entry or tool calls gh_state_write.
  - tools/pr_link_merged.py (the linker, row 2196) writes only the row pr (pr_set.kv_writer, :277), never gh_state.
  - so for a row linked to a MERGED PR nothing wrote gh_state, and tools/merged_to_5.py:171 refused 'the row pr is not the gh_state pr None'. This tool is the missing writer (AP2).
Facts for one row come from the merged feed entry of row 2210 (pr_merged_feed.read_list, shared with merged_to_5): number, head_sha, merged_at, merge_commit_sha. The write is gh_state_writer.write_gh_state (the guarded path, compare-and-set, logged; no hand KV write). The row link is the title 'Row N' only (merged_to_5.title_row). Only a stage 2 row whose pr IS the entry number is written.
Dry by default (`WOULD WRITE`), --apply writes. A row whose gh_state names ANOTHER pr, or the same pr on another head, is NOT overwritten: `NOT CHECKED: ticket T: gh_state is for PR a, the row pr is b`. One NOT CHECKED row never stops the others. rc 2 when any row is NOT CHECKED, else 0.
LIMIT (checks): the feed of row 2210 carries no check runs, so gh_state.checks stays EMPTY and tools/merged_to_5.py (lines 188-195, unchanged) stays NOT CHECKED 'the row has no gh_state.checks runs' on every row. The 2 to 5 move can complete ONLY when the feed entry carries `checks` [[name, conclusion, ts], ...] with Bifrost CI and Scan success (they are then recorded by the writer), or when something else records Tests and Scan on the row head. Nothing here invents a check. Not run against the live KV (NOT CHECKED)."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import gh_state_writer, kv_ledger, merge_event as me  # noqa: E402
import merged_to_5 as m5  # noqa: E402

NAME = "merged-gh-state"


def plan_row(t, row, prs):
    """PURE. -> ("write", facts, line) | ("not_checked", None, line) | ("skip", None, None)"""
    if not isinstance(row, dict):
        return "not_checked", None, "NOT CHECKED: ticket %s: the row is not an object" % t
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked as e:
        return "not_checked", None, "NOT CHECKED: %s" % e
    pr = row.get("pr")
    if st != 2 or not me._pr(pr):
        return "skip", None, None
    rec = prs.get(str(pr))
    if not isinstance(rec, dict):
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s is not in the merged feed, no gh_state written" % (t, pr)
    tr, why = rec.get("title_row", (None, "no title read"))
    if tr != str(t):
        return "not_checked", None, "NOT CHECKED: ticket %s: PR %s: %s" % (t, pr, why or "the title is Row %s, not Row %s" % (tr, t))
    head, sha = m5._head(rec.get("head_sha")), me._sha40(rec.get("merge_sha"))
    ma = rec.get("merged_at")
    if head is None or sha is None or not (isinstance(ma, str) and m5._merged_at_ok(ma)):
        return "not_checked", None, "NOT CHECKED: ticket %s: the MERGED record of PR %s is partial (head_sha, merge_sha, merged_at with a timezone), no gh_state written" % (t, pr)
    ck = rec.get("checks")
    if ck is not None and not m5._checks_ok(ck):
        return "not_checked", None, "NOT CHECKED: ticket %s: the checks of PR %s are not [name, conclusion, ts], no gh_state written" % (t, pr)
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    if g.get("pr") is not None and str(g["pr"]) != str(pr):
        return "not_checked", None, "NOT CHECKED: ticket %s: gh_state is for PR %s, the row pr is %s; not overwritten" % (t, g["pr"], pr)
    if g.get("head_sha") not in (None, "", head):
        return "not_checked", None, "NOT CHECKED: ticket %s: gh_state head %s is not the merged head %s of PR %s; not overwritten" % (t, g.get("head_sha"), head, pr)
    facts = {"pr": pr, "head_sha": head, "merged_at": ma, "merge_sha": sha, "repo": rec.get("repo")}
    if ck is not None:
        facts["checks"] = ck
    return "write", facts, "ticket %s: gh_state pr %s head %s merged_at %s" % (t, pr, head[:8], ma)


def run(kvl, rows, prs, apply=False):
    """-> (lines, not_checked, written). One bad row never stops the rest."""
    lines, nc, w = [], 0, 0
    for t in sorted(rows, key=lambda x: (len(x), x)):
        try:
            kind, facts, line = plan_row(t, rows[t], prs)
        except Exception as e:      # noqa: BLE001
            kind, facts, line = "not_checked", None, "NOT CHECKED: ticket %s: the row could not be read (%s)" % (t, type(e).__name__)
        if kind == "skip":
            continue
        if kind != "write":
            lines.append(line)
            nc += 1
            continue
        try:
            r = gh_state_writer.write_gh_state(kvl, t, facts, by=NAME, cmd=NAME, reason="gh_state from the merged feed (row 2250)", apply=apply)
        except Exception as e:      # noqa: BLE001
            lines.append("NOT CHECKED: ticket %s: %s: %s" % (t, type(e).__name__, str(e)[:200]))
            nc += 1
            continue
        if r["refused"]:
            lines.append("NOT CHECKED: ticket %s: %s" % (t, "; ".join(r["notes"])))
            nc += 1
            continue
        if not r["changed"]:
            lines.append("ticket %s: gh_state already as the feed says (nothing written)" % t)
            continue
        w += 1
        lines.append("%s %s" % ("WROTE" if r["applied"] else "WOULD WRITE", line))
        if "checks" not in facts:
            lines.append("ticket %s: checks empty: merged_to_5 stays NOT CHECKED until Tests and Scan are on the row head" % t)
    return lines, nc, w


def main(argv=None, opener=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.prs:
        print("usage: --prs FILE is required", file=sys.stderr)
        return 2
    try:
        prs, window_from, written_at = m5._load_prs(a.prs)
    except (OSError, ValueError, RecursionError) as e:
        print("NOT CHECKED: PR data %s: %s (nothing written)" % (a.prs, e))
        return 2
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        rows = kvl.rows()
        if not isinstance(rows, dict) or not all(isinstance(k, str) for k in rows):
            print("NOT CHECKED: the KV rows are not an object keyed by ticket text (nothing written)")
            return 2
        lines, nc, w = run(kvl, rows, prs, apply=a.apply)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print("\n".join(lines + ["merged-gh-state %s written=%d not_checked=%d feed written_at=%d window_from=%d" % ("apply" if a.apply else "dry-run", w, nc, written_at, window_from)]).encode("utf-8", "backslashreplace").decode("utf-8"))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
