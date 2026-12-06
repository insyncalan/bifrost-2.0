#!/usr/bin/env python3
"""live_gates_write --kv --facts FILE [--apply]: store the gate values of a stage 2 to 6 row with an OPEN PR on the KV row as live_gates = {pr, head_sha, at, gates, basis}, from a caller-made facts file {ticket: {repo, pr, head_sha, merge_state, checks: {runs, statuses}, reads, pr_author}}. reads = the GitHub issue-comment objects of the PR's READ lines. Dry by default; KV only; never calls GitHub; never moves a stage; writes nothing when only `at` would change and it is under 600 s old.
Exit 0 = every ticket done or unchanged, 1 = a rule refused (REFUSED: PR differs from the row's, stage not 2 to 6), 2 = anything NOT CHECKED."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import gate_results, kv_ledger, live_gates, read_record  # noqa: E402
import exit_tick  # noqa: E402

NAME = "live-gates-write"


def one(kvl, t, facts, apply):
    """-> (line, rc) for one ticket."""
    try:
        r = live_gates.write_live_gates(kvl, t, facts, by=NAME, cmd=NAME, reason="live_gates from the open PR facts", apply=apply)
    except kv_ledger.NotChecked as ex:
        return "%s: %s" % (t, ex), 2
    except Exception as ex:   # a stale revision, a guard refusal or a failed write: this ticket only
        if any(c.__name__ == "DirectWriteRefused" for c in type(ex).__mro__):
            return "%s: REFUSED: %s" % (t, ex), 1
        return "%s: NOT CHECKED: %s: %s" % (t, type(ex).__name__, ex), 2
    if r["changed"]:
        return ("%s: written (rev %s)" % (t, r["rev"]) if r["applied"] else "%s: would write live_gates %s" % (t, " ".join("%s=%s" % kv for kv in r["new"]["live_gates"]["gates"].items()))), 0
    if r["refused"]:
        return "%s: %s" % (t, "; ".join(r["notes"])), (2 if any(n.startswith(read_record.NC) for n in r["notes"]) else 1)
    return "%s: no change" % t, 0


def gate_line(kvl, t, facts, apply):
    """#2121: the tick also leaves the stage 2 and 3 gate results (and read/merge) on the row, through the guarded writer. -> a suffix for the ticket's line ('' when nothing to say); a failure is a suffix, never a stop."""
    try:
        res = gate_results.tick_results(kvl.get(t)[0] if kvl.get(t) else None, facts)
        if not res:
            return ""
        r = gate_results.write_gate_results(kvl, t, res, by=NAME, cmd=NAME, reason="gate results from the open PR facts", apply=apply)
    except Exception as ex:
        return "; gate_results NOT CHECKED: %s: %s" % (type(ex).__name__, str(ex)[:150])
    if r["refused"]:
        return "; gate_results " + "; ".join(r["notes"])
    return "; gate_results written (rev %s)" % r["rev"] if r["applied"] else ("; gate_results would write %d" % len(res) if r["changed"] else "")


def lines(kvl, facts, apply=False):
    """-> ([one line per ticket], exit code)."""
    out, rc = [], 0
    for t in sorted(facts, key=lambda x: (len(x), x)):
        ln, c = one(kvl, t, facts[t], apply)
        if c == 0:      # a refused or not checked live_gates write leaves no gate results either
            ln += gate_line(kvl, t, facts[t], apply)
        out.append(ln)
        rc = 2 if 2 in (rc, c) else max(rc, c)
    return out, rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--facts")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.facts:
        print("usage: --facts FILE is required", file=sys.stderr)
        return 2
    try:
        facts = exit_tick._load(a.facts)
        if not isinstance(facts, dict):
            raise ValueError("facts must be an object {ticket: facts}")
    except (OSError, ValueError) as e:
        print("NOT CHECKED: facts file: %s" % e, file=sys.stderr)
        return 2
    kvl = kv_ledger.cli_open(NAME)
    if kvl is None:
        return 2
    try:
        out, rc = lines(kvl, {str(k): v for k, v in facts.items()}, apply=a.apply)
    finally:
        kvl.close()
    print("\n".join(out))
    return rc


if __name__ == "__main__":
    sys.exit(main())
