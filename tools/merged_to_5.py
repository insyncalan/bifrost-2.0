#!/usr/bin/env python3
"""merged_to_5 (row 2198): move a KV row at engine stage 2 (Build) to 5 (Merged) when its PR is MERGED on the row's exact head.

    python3 tools/merged_to_5.py --kv --prs FILE [--apply]

--prs FILE is the stored PR data (a copy made by the caller, the tool never calls GitHub): a json object {"<pr number>": {"state": "MERGED"|"OPEN"|"CLOSED", "head_sha": 40 hex, "merged_at": ISO time, "merge_sha": 40 hex, "repo": "insyncalan/bifrost-2.0", "checks": [[name, conclusion, ts], ...]}}.
A row at stage 2 whose `pr` (row 2196 sets it) has a MERGED record on the row's own head (gh_state.head_sha, 40 lowercase hex) is moved to 5 by the ONE merge_event.kv_writer write (the guard's merge_gate checks pr, merged state, merged_at, head, Tests and Scan, and a counted READ APPROVE on that head: nothing is waived here; the table row is T42 MERGED_EXTERNAL, from 2 to 5, taken by kv_plan only with this tool's evidence flag).
Dry by default: `WOULD MOVE` lines, nothing written; --apply writes. Lines: MOVED | WOULD MOVE ticket T: stage 2 -> 5, PR n MERGED on head <40 hex> | ticket T: refused: <reason> (no PR, open, closed not merged, head differs, hostile pr or head) | ticket T: duplicate (a row at 5 or 6 is not written again) | NOT CHECKED: <reason>.
A PR state that is not there, not one of the three words or a MERGED record with no merged_at, merge_sha or checks is NOT CHECKED, never MERGED. A guard refusal is NOT CHECKED with the guard's words and `change for Alan`; nothing is bypassed and no guard file is edited.
Exit 0 = every row moved, listed refused or duplicate; 2 = anything NOT CHECKED, the PR data or the KV not readable (nothing written then). Rows at other stages are not read.
LIMIT: not run against the live KV (NOT CHECKED); the live guard's READ APPROVE evidence is read by the guard, not here."""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import kv_ledger, merge_event as me  # noqa: E402
import exit_tick  # noqa: E402

NAME = "merged-to-5"
STATES = ("MERGED", "OPEN", "CLOSED")
_HEAD = re.compile(r"\A[0-9a-f]{40}\Z")


def _head(x):
    return x if isinstance(x, str) and _HEAD.match(x) else None


def plan_row(t, row, prs):
    """PURE. -> ("candidate", env, line) | ("refused", None, line) | ("not_checked", None, line) | ("skip", None, None) for one KV row."""
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked as e:
        return "not_checked", None, "NOT CHECKED: %s" % e
    pr = row.get("pr")
    if st in (5, 6):
        if me._pr(pr) and str(pr) in prs:
            return "duplicate", None, "ticket %s: duplicate (already at stage %s, nothing written)" % (t, st)
        return "skip", None, None
    if st != 2:
        return "skip", None, None
    if pr is None:
        return "refused", None, "ticket %s: refused: no PR on the row" % t
    if not me._pr(pr):
        return "refused", None, "ticket %s: refused: the row pr %r is not a whole number from 1 to %d" % (t, pr, me.PR_MAX)
    rec = prs.get(str(pr))
    state = rec.get("state") if isinstance(rec, dict) else None
    if state not in STATES:
        return "not_checked", None, "NOT CHECKED: ticket %s: the state of PR %s is not read (%r), never MERGED" % (t, pr, state)
    if state != "MERGED":
        return "refused", None, "ticket %s: refused: PR %s is %s, not MERGED" % (t, pr, state)
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    rowhead, prhead = _head(g.get("head_sha")), _head(rec.get("head_sha"))
    if rowhead is None:
        return "refused", None, "ticket %s: refused: the row head %r is not 40 lowercase hex" % (t, g.get("head_sha"))
    if prhead is None:
        return "refused", None, "ticket %s: refused: the head %r of PR %s is not 40 lowercase hex" % (t, rec.get("head_sha"), pr)
    if rowhead != prhead:
        return "refused", None, "ticket %s: refused: PR %s merged on head %s, the row head is %s" % (t, pr, prhead, rowhead)
    ts = me._epoch(rec.get("merged_at")) if isinstance(rec.get("merged_at"), str) else None
    sha = me._sha40(rec.get("merge_sha"))
    ck = rec.get("checks")
    if ts is None or sha is None or not (isinstance(ck, list) and ck):
        return "not_checked", None, "NOT CHECKED: ticket %s: the MERGED record of PR %s is partial (merged_at, merge_sha or checks not read)" % (t, pr)
    ev = {"pr": pr, "sha": sha, "merged_by": NAME, "ts": ts, "outside_pipeline": False, "title": None, "ticket": t,
          "merged_at": rec["merged_at"], "head_sha": prhead, "merge_sha": sha, "checks": ck}
    env = me.build_envelope(ev, {"ticket": t}, t)
    env["event"]["merged_pr_evidence"] = True
    if isinstance(rec.get("repo"), str):      # "insyncalan/bifrost-2.0" makes gh_state_writer record the Bifrost CI run as the Tests input (the guard then needs Scan too); any other text is the clark default
        env["event"]["gh_state_facts"]["repo"] = rec["repo"]
    return "candidate", env, "stage 2 -> 5, PR %s MERGED on head %s" % (pr, prhead)


def _words(e):
    return "%s: %s" % (type(e).__name__, str(e)[:300])


def run(rows, prs, write=None, rules=None):
    """-> (lines, not_checked count, moved count). write None = dry (kv_plan only); a writer = the live write, one per row."""
    rules = rules if rules is not None else me.back_move.load_rules()
    lines, nc, moved = [], 0, 0
    for t in sorted(rows, key=lambda x: (len(x), x)):
        kind, env, line = plan_row(t, rows[t], prs)
        if kind == "skip":
            continue
        if kind != "candidate":
            lines.append(line)
            nc += kind == "not_checked"
            continue
        try:
            if write is None:
                new, _ = me.kv_plan(rows[t], env, rules)
                out = {"applied": new is not None}
            else:
                out = write(env)
        except Exception as e:      # noqa: BLE001  (a refusal is listed, the rest go on)
            lines.append("NOT CHECKED: ticket %s: %s (change for Alan if the guard must change: it refuses this 2 -> 5 write; nothing bypassed, no guard edit)" % (t, _words(e)))
            nc += 1
            continue
        if out.get("applied") is False:
            lines.append("ticket %s: duplicate (nothing written)" % t)
            continue
        moved += 1
        lines.append("%s ticket %s: %s" % ("MOVED" if write is not None else "WOULD MOVE", t, line))
    return lines, nc, moved


def main(argv=None, opener=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs")
    ap.add_argument("--apply", action="store_true", help="write the moves (default: dry)")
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
        prs = exit_tick._load(a.prs)
        if not isinstance(prs, dict):
            raise ValueError("the PR data must be a json object")
    except (OSError, ValueError, RecursionError) as e:
        print("NOT CHECKED: PR data %s: %s (nothing written)" % (a.prs, e))
        return 2
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        lines, nc, moved = run(kvl.rows(), prs, me.kv_writer(kvl, by=NAME, cmd=NAME) if a.apply else None)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print("\n".join(lines + ["merged-to-5 %s moved=%d not_checked=%d" % ("apply" if a.apply else "dry-run", moved, nc)] + ([] if a.apply else ["dry: nothing was written (add --apply)"])))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
