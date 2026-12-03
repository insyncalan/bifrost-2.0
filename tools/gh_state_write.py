#!/usr/bin/env python3
"""gh_state_write --kv --facts FILE [--apply]: fill the Merged gate (KV 7) inputs (gh_state) of KV rows from a caller-made facts file {ticket: {pr, merged_at, head_sha, merge_sha, checks}}. Dry by default; KV only (no sqlite mode); never calls GitHub; never moves a stage."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import gh_state_writer, kv_ledger  # noqa: E402
import exit_tick  # noqa: E402

NAME = "gh-state-write"


def lines(kvl, facts, apply=False):
    """-> ([one line per ticket], exit code): 2 when anything is NOT CHECKED, else 0."""
    out, rc = [], 0
    for t in sorted(facts, key=lambda x: (len(x), x)):
        try:
            r = gh_state_writer.write_gh_state(kvl, t, facts[t], by=NAME, cmd=NAME, reason="gh_state from the collector facts", apply=apply)
        except (kv_ledger.NotChecked, gh_state_writer.DriverError) as e:
            out.append("%s: %s" % (t, e))
            rc = 2
            continue
        except Exception as e:
            if any(c.__name__ == "DirectWriteRefused" for c in type(e).__mro__):   # the guard's refusals (StageGateRefused is a subclass); the guard module is the tower's, not importable here
                out.append("%s: REFUSED: %s" % (t, e))
            else:   # a stale revision (nats wrong last sequence) or any failed write: this ticket only
                out.append("%s: NOT CHECKED: the row changed while writing (%s), not written" % (t, type(e).__name__))
            rc = 2
            continue
        if r["refused"]:
            out.append("%s: NOT CHECKED: %s" % (t, "; ".join(r["notes"])))
            rc = 2
            continue
        out.append("%s: written (rev %s)" % (t, r["rev"]) if r["applied"] else "%s: would write gh_state" % t if r["changed"] else "%s: no change" % t)
        for n in r["notes"]:
            out.append("%s: NOT CHECKED: %s" % (t, n))
            rc = 2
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
