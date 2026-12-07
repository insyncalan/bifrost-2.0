#!/usr/bin/env python3
"""merged_to_5 --kv --prs FILE [--ticket T ...] [--apply]: row 2198. A row at engine stage 2 whose PR is MERGED on the exact head moves to 5 (Merged) by that evidence, through the guard, skipping 3 and 4 only because the merge happened (Romanoff PM 07-12).
FILE is the STORED PR data, a json object {ticket: {pr, state, head_sha, merged_at, merge_sha, checks[, repo]}} made by a collector (this tool never calls GitHub and never writes the file). The row must carry the same pr (row 2196 sets it).
The tool writes the evidence it reads (pr, merged_at, head sha, merge sha, CI and Scan runs) into gh_state through merge_event.kv_plan (the table row is T27, MERGED from 2 to 5) and then the move, in ONE guard.write; the guard checks it (merge_gate: Tests/Bifrost CI, Scan, a counted READ APPROVE on that head). No gate is waived and ledger_guard.py is not edited.
Per ticket: moved | would move (dry) | duplicate (the row is at 5 or 6 already, nothing written) | REFUSED (no PR on the row, open or closed-not-merged PR, a pr or head that is not a plain value or is not the row's, a row not at stage 2: nothing written) | NOT CHECKED (the PR data is missing, an error, partial, or the guard refuses: its words are printed and the change for Alan is named).
Dry by default; --apply writes. guard.write is the only write. Exit 0 = every row moved, would move or duplicate; 1 = anything REFUSED; 2 = anything NOT CHECKED or the KV not reachable (2 wins). No --ticket = every row at engine stage 2 of the KV.
LIMIT: the real merge_gate of the tower is NOT CHECKED here (the tests use a stand-in guard); not run against the live KV."""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import back_move, gh_state_writer, kv_ledger, merge_event  # noqa: E402

NAME = "merged-to-5"
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
STAGE_FROM = 2
ALAN = ("change for Alan: the guard's merge_gate must accept a write to engine 5 from engine 2 when gh_state shows the PR merged on the exact head with its CI, Scan and a counted READ APPROVE; "
        "this tool edits no guard file and bypasses nothing")


def _sha(x):
    return isinstance(x, str) and bool(_SHA40.match(x))


def _show(x):
    return repr(x)[:60]


def decide(ticket, row, rec, rules):
    """PURE. -> dict(kind, line, new, pr, head, merge_sha): kind is move | duplicate | refused | not_checked. `new` (the row to write) only for move."""
    def out(kind, line, **k):
        return dict(dict(kind=kind, line=line, new=None, pr=None, head=None, merge_sha=None), **k)
    if not isinstance(row, dict):
        return out("not_checked", "NOT CHECKED: %s: ticket has no row in the KV, nothing written" % ticket)
    try:
        st = kv_ledger.row_engine_stage(row, ticket)[0]
    except kv_ledger.NotChecked as e:
        return out("not_checked", "NOT CHECKED: %s: %s, nothing written" % (ticket, e))
    if st in (5, 6):
        return out("duplicate", "%s: duplicate, already at engine stage %s: nothing written" % (ticket, st))
    if st != STAGE_FROM:
        return out("refused", "REFUSED %s: engine stage %s is not 2 (3 and 4 take their own path, this move is for stage 2 only), nothing written" % (ticket, st))
    rpr = row.get("pr")
    if not merge_event._pr(rpr):
        return out("refused", "REFUSED %s: the row has no usable pr (%s: a whole number from 1 to %d is needed; row 2196 sets it), nothing written" % (ticket, _show(rpr), merge_event.PR_MAX))
    if not isinstance(rec, dict) or "error" in rec or not isinstance(rec.get("state"), str):
        why = "no stored PR data" if not isinstance(rec, dict) else "the PR read failed (%s)" % _show(rec.get("error")) if "error" in rec else "the PR data has no state (partial)"
        return out("not_checked", "NOT CHECKED: %s: PR %s state not read: %s, nothing written" % (ticket, rpr, why))
    state = rec["state"]
    if state != "MERGED":
        if state in ("OPEN", "CLOSED"):
            return out("refused", "REFUSED %s: PR %s is %s, not MERGED (an open PR passes 3 and 4), nothing written" % (ticket, rpr, state))
        return out("not_checked", "NOT CHECKED: %s: PR %s state %s is not one of OPEN, CLOSED, MERGED, nothing written" % (ticket, rpr, _show(state)))
    if not merge_event._pr(rec.get("pr")) or rec["pr"] != rpr:
        return out("refused", "REFUSED %s: the stored PR %s is not the row's pr %s, nothing written" % (ticket, _show(rec.get("pr")), rpr))
    head = rec.get("head_sha")
    if not _sha(head):
        return out("refused", "REFUSED %s: PR %s head %s is not 40 lowercase hex characters, nothing written" % (ticket, rpr, _show(head)))
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    rhead = g.get("head_sha")
    if rhead is not None and (not _sha(rhead) or rhead != head):
        return out("refused", "REFUSED %s: PR %s merged on head %s, the row holds head %s: not the exact head, nothing written" % (ticket, rpr, head[:8], _show(rhead)))
    gaps = [k for k in ("merged_at", "merge_sha", "checks") if rec.get(k) in (None, "", [])]
    if gaps:
        return out("not_checked", "NOT CHECKED: %s: PR %s MERGED on head %s but the data is partial (%s not read), nothing written" % (ticket, rpr, head[:8], ", ".join(gaps)))
    if not merge_event.merge_allowed(rules, STAGE_FROM, True):
        return out("not_checked", "NOT CHECKED: %s: the transition table has no MERGED row from engine stage 2 to 5 (T27), nothing written" % ticket)
    facts = {"pr": rpr, "merged_at": rec["merged_at"], "head_sha": head, "merge_sha": rec["merge_sha"], "checks": rec["checks"]}
    if rec.get("repo") is not None:
        facts["repo"] = rec["repo"]
    # hand_merge True only opens the table row T27 (MERGED from 2); the evidence is the PR merged on the exact head, checked above, and the guard checks the rest
    env = {"ticket": ticket, "ts": None, "event": {"pr": rpr, "sha": rec["merge_sha"], "hand_merge": True, "gh_state_facts": facts}}
    try:
        new, notes = merge_event.kv_plan(row, env, rules)
    except kv_ledger.NotChecked as e:
        return out("not_checked", "NOT CHECKED: %s: %s, nothing written" % (ticket, e))
    if new is None:
        return out("duplicate", "%s: duplicate, this merge is recorded already: nothing written" % ticket)
    miss = gh_state_writer.missing_for_stage7(new)
    if miss:
        return out("not_checked", "NOT CHECKED: %s: the gate inputs are not complete: %s; nothing written" % (ticket, "; ".join(miss)))
    return out("move", None, new=new, pr=rpr, head=head, merge_sha=rec["merge_sha"])


def reason_of(d):
    return "merged_to_5: PR %s MERGED on head %s (merge %s): evidence, stages 3 and 4 not passed" % (d["pr"], d["head"], d["merge_sha"])


def guard_words(e):
    return "%s: %s" % (type(e).__name__, str(e)[:300])


def run(kvl, prs, tickets=None, apply=False, rules=None):
    """-> (exit code, lines). Reads the rows from kvl, writes through kvl.guard.write only when `apply`."""
    rules = rules if rules is not None else back_move.load_rules()
    lines, codes = [], set()
    if tickets is None:
        rows = kvl.rows()
        tickets = []
        for t, r in rows.items():
            try:
                if kv_ledger.row_engine_stage(r, t)[0] == STAGE_FROM:
                    tickets.append(t)
            except kv_ledger.NotChecked:
                continue
        tickets.sort(key=lambda t: (len(str(t)), str(t)))
    n = {"moved": 0, "would": 0, "duplicate": 0, "refused": 0, "not_checked": 0}
    for t in tickets:
        got = kvl.get(t)
        row, rev = got if got else (None, None)
        d = decide(t, row, prs.get(str(t)) if isinstance(prs, dict) else None, rules)
        if d["kind"] != "move":
            lines.append(d["line"])
            n[d["kind"]] += 1
            codes.add({"refused": 1, "not_checked": 2}.get(d["kind"], 0))
            continue
        what = "KV stage %s -> %s, PR %s MERGED on head %s" % (row.get("stage"), d["new"].get("stage"), d["pr"], d["head"])
        if not apply:
            lines.append("dry run %s: would move %s; nothing written (add --apply)" % (t, what))
            n["would"] += 1
            continue
        try:
            merge_event.guard_write(kvl, t, d["new"], rev, row, kvl.by, NAME, reason_of(d))
        except Exception as e:      # noqa: BLE001  (a guard refusal or a failed write is listed, the rest go on)
            lines.append("NOT CHECKED: %s: the guard did not take the move (nothing written): %s" % (t, guard_words(e)))
            if type(e).__name__.endswith("Refused"):
                lines.append("%s: %s" % (t, ALAN))
            n["not_checked"] += 1
            codes.add(2)
            continue
        lines.append("applied %s: %s" % (t, what))
        n["moved"] += 1
    lines.append("merged_to_5 %s moved=%d would_move=%d duplicate=%d refused=%d not_checked=%d" % ("apply" if apply else "dry-run", n["moved"], n["would"], n["duplicate"], n["refused"], n["not_checked"]))
    return (2 if 2 in codes else 1 if 1 in codes else 0), lines


def main(argv=None, opener=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--prs", help="the stored PR data, a json object {ticket: {pr, state, head_sha, merged_at, merge_sha, checks}}")
    ap.add_argument("--ticket", action="append")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        out("usage: --kv is required (this tool has no sqlite mode)")
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.prs:
        out("usage: --prs FILE is required")
        return 2
    import json
    try:
        prs = json.loads(Path(a.prs).read_text(encoding="utf-8"))
        if not isinstance(prs, dict):
            raise ValueError("not a json object")
    except (OSError, ValueError) as e:
        out("NOT CHECKED: --prs %s: %s: %s, nothing written" % (a.prs, type(e).__name__, str(e)[:100]))
        return 2
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        code, lines = run(kvl, prs, a.ticket, a.apply)
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    finally:
        kvl.close()
    out("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
