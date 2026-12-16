#!/usr/bin/env python3
"""C12 (design v2.0, BUILD_STOPPED -> 1 Ready for Build): the DRY caller for the re-entry queue. It puts the stopped tickets first in the Ready queue (pickup.reentry_queue: oldest stop first,
no duplicates) and runs pickup.pickup_plan on that queue, each ticket on its own entry check. It prints the plan as JSON: who enters, who is skipped and why. Without --apply it WRITES NOTHING (dry, the default): no event is recorded, no branch is ordered, and there is NO second copy of the ledger (no sqlite, json or snapshot): the one ledger is the KV bucket ITEMS, read live
through kv_ledger.KVLedger (rows()). A re-pickup cuts a fresh branch from main with a new clock: that is the pickup path, not this tool.
--apply (row 2061): for each entering ticket that is stopped, ONE KVLedger.move to engine stage 2 with `stopped` set to null in the same write (one compare-and-set, if_rev = the revision read). A ticket that is not stopped, skipped or
already past stage 1 is not written. A row changed since the read is refused (the kv_ledger line, nothing written, exit 2); any not-checked line in the plan means no write at all (exit 2).

  python3 tools/reentry_tick.py --kv [--apply] [--queue q.json] [--facts f.json] [--lead Stark] [--have 0] [--limit 10]

--queue ["1388", ...] the Ready queue, top first. --facts {ticket: entry_check facts} (see bifrost.entry_check); a ticket without facts is skipped as "not checked". --have is the Build count of --lead.
The stopped tickets are read from the KV rows themselves: the optional `stopped` field {at, reason, by} (kv_ledger.stopped_rows), oldest "at" first. A malformed `stopped` field is NOT CHECKED (listed in "not_checked").
A ticket the KV holds at an engine stage other than 1 (Ready for Build), or not at all, is skipped. A key whose read failed (kvl.failed_lines()), a KV stage outside 0..8 and a (stage, sub_state) outside the rules are NOT CHECKED.
Exit: 0 the plan was printed with nothing not checked; 2 not checked: the KV or an input could not be read, a key failed, a stage is bad, or a fact is NOT CHECKED."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import entry_check, kv_ledger, kv_pickup_plan as kv_plan, pickup  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import kv_write_open  # noqa: E402
import exit_tick  # noqa: E402

BAD_STOP = "ticket %s: the `stopped` field of its KV row is malformed (needs at, reason, by)"


def _load(p):
    if not p:
        return None
    return exit_tick._load(p)


def _stops_and_bad(rows):
    """PURE. ([(ticket, stop time)], sorted tickets whose `stopped` field is malformed)."""
    stops, bad = kv_ledger.stopped_rows(rows)
    out = []
    for t, s in stops.items():
        at = s["at"]
        try:
            if isinstance(at, bool) or not isinstance(at, (int, float)):      # row 2191 AP3: a stop time is a number, not a string or a flag
                raise TypeError("not a number")
            out.append((t, int(at)))
        except (TypeError, ValueError, ArithmeticError):      # OverflowError (1e400 parses to inf) is an ArithmeticError
            bad.append(t)
    return out, sorted(set(bad), key=str)


def stops_of_rows(rows):
    """PURE. ([(ticket, stop time)], [not checked lines]) from the `stopped` field of the KV rows (kv_ledger.stopped_rows): a well-formed stop is read, a malformed one is NOT CHECKED."""
    out, bad = _stops_and_bad(rows)
    return out, [BAD_STOP % t for t in bad]


def claim_lead(f):
    """The one claim owner of a ticket's entry facts (claim.owners, as entry_check reads it), else None (not read, several owners, blank). Row 1940: for a stage-1 ticket that is not stopped the plan also skips it when this lead is not the KV row owner."""
    c = f.get("claim") if isinstance(f, dict) else None
    o = c.get("owners") if isinstance(c, dict) else None
    if isinstance(o, list) and len(set(map(str, o))) == 1 and all(isinstance(x, str) for x in o) and o[0].strip():
        return o[0]
    return None


def claim_owners(f):
    """The claim.owners list of a ticket's entry facts, else None."""
    c = f.get("claim") if isinstance(f, dict) else None
    return c.get("owners") if isinstance(c, dict) else None


def own_branch(t, f):
    """Row 2146 F2: gather is the only setter of the branch fact. A caller fact `branch` is kept only when it is exactly row-<ticket> and the fact ticket is this ticket; any other value is dropped (never passed to the reader)."""
    if isinstance(f, dict) and f.get("branch") is not None and (f.get("branch") != "row-%s" % t or str(f.get("ticket")) != str(t)):      # second read: the reader gets f["ticket"], so it must be this row's
        f = {k: v for k, v in f.items() if k != "branch"}
    return f


def plan(rows, queue, facts, lead, have, limit, failed=(), head_reader=None):
    """PURE (rows = {ticket: KV row dict}; nothing is read or put here). failed = the NOT CHECKED lines of the keys that could not be read."""
    facts = facts if isinstance(facts, dict) else {}     # a facts input that is not a dict reads as no facts
    st, nc = stops_of_rows(rows)
    bad_stop = set(_stops_and_bad(rows)[1])
    st = [(t, at, claim_lead(facts.get(t))) for t, at in st]
    nc = nc + list(failed)
    q = pickup.reentry_queue(st, [str(t) for t in queue])
    not_ready = {}
    for t in q:
        try:
            es = kv_ledger.row_engine_stage(rows[t], t) if t in rows else (None, False)
            if t in rows and es[0] is None:
                raise kv_ledger.NotChecked("ticket %s: KV stage %r is outside 0..8" % (t, rows[t].get("stage") if isinstance(rows[t], dict) else None))
        except kv_ledger.NotChecked as e:
            not_ready[t] = ["not checked: %s" % e]
            nc.append("NOT CHECKED: %s" % str(e).replace("NOT CHECKED: ", ""))
            continue
        if es[0] != 1:
            not_ready[t] = ["not in Ready for Build in the KV (engine stage %s)" % (es[0],)]
    for t in q:     # a malformed stop is not read as "not stopped": the ticket is not checked for every lead
        if t in bad_stop:
            not_ready[t] = ["not checked: the stopped field of the KV row is malformed", pickup._lead_name(claim_lead(facts.get(t)))]     # the owner name follows the check names

    stopped_set = {s[0] for s in st}

    def ok(t, _lead):
        if t in not_ready:
            return {"result": "fail", "failing": [{"check": w} for w in not_ready[t]]}
        f = facts.get(t)
        if not isinstance(f, dict):
            raise LookupError("no entry facts")
        res = entry_check.entry_check(own_branch(t, f), **({} if head_reader is None else {"head_reader": head_reader}))
        og = None if t in stopped_set else kv_plan.owner_gate(rows.get(t), claim_owners(f))
        if res.get("result") == "pass" and og and not og["allow"]:      # row 1940: a stage-1 ticket that is not stopped needs claim lead == KV row owner
            return {"result": "fail", "failing": [{"check": og["line"]}]}
        return res
    got = pickup.pickup_plan({lead: have}, [lead], q, limit, ok, {t: ld for t, _, ld in st})
    return {"dry": True, "lead": lead, "stopped": [t for t, _, _ in st], "queue": q,
            "enter": [{"lead": l, "ticket": t, "re_entry": t in {s[0] for s in st}} for l, t in got["entries"]],
            "skipped": [{"ticket": t, "why": c or ["entry check failed"]} for t, c in got["skipped"]],
            "shortfall": [{"lead": l, "have": h, "short": s, "why": w} for l, h, s, w in got["shortfall"]],
            "not_checked": nc}


def kv_failed(kvl):
    """The NOT CHECKED lines of the keys the last kvl.rows() could not read."""
    f = getattr(kvl, "failed_lines", None)
    return list(f()) if callable(f) else []


def _apply(kvl, rows, out):
    """The writes of --apply (only when nothing is not checked): one KVLedger.move per entering stopped ticket. Adds out["applied"]; a refused row, a lost compare-and-set or a guard refusal is appended to out["not_checked"] as `NOT CHECKED: ticket T not written (<ExceptionType>)` and the loop goes on; the tickets already written stay listed in out["applied"]."""
    out["dry"] = False
    out["applied"] = []
    stopped = False
    for e in out["enter"]:
        t = e["ticket"]
        if not e["re_entry"]:
            continue
        if stopped:      # row 2276: the queue was unreachable on an earlier ticket; this one was never tried: NOT CHECKED, never applied
            out["not_checked"].append("NOT CHECKED: ticket %s not tried: the queue stopped the run, nothing written" % t)
            continue
        try:
            got = kvl.get(t)
            if got is None or got[0] != rows.get(t):        # the row is not the one the plan was made on
                raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % t)
            res = kvl.move(t, "2", cmd="reentry_tick", reason="re-entry of a stopped ticket", apply=True, fields={"stopped": None}, if_rev=got[1])
        except kv_ledger.QueueUnreachable:      # row 2276: one line, the loop stops, no direct write
            out["not_checked"].append(kv_ledger.QUEUE_UNREACHABLE)
            stopped = True
            continue
        except kv_ledger.NotChecked as ex:
            out["not_checked"].append(str(ex))
            continue
        except Exception as ex:     # noqa: BLE001  (a lost compare-and-set or a guard refusal on ONE ticket: that ticket is NOT CHECKED, the ones already written stay in out["applied"], never a traceback)
            out["not_checked"].append("NOT CHECKED: ticket %s not written (%s)" % (t, type(ex).__name__))
            continue
        out["applied"].append({"ticket": t, "frm": res["frm"], "to": res["to"], "applied": res["applied"]})


def run_kv(kvl, queue, facts=None, lead="lead", have=0, limit=10, apply=False, head_reader=None):
    """-> (exit code, plan). The one read is kvl.rows(); 2 when anything is not checked, else 0. apply: write the entering stopped tickets (see _apply), only when nothing is not checked."""
    rows = kvl.rows()
    out = plan(rows, queue, facts, lead, have, limit, kv_failed(kvl), **({} if head_reader is None else {"head_reader": head_reader}))
    if apply and not out["not_checked"]:
        _apply(kvl, rows, out)
    return (2 if out["not_checked"] else 0), out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true", required=True, help="read the live KV (the one ledger), read; writes only with --apply")
    ap.add_argument("--apply", action="store_true", help="write the entering stopped tickets (one compare-and-set move each); dry by default")
    ap.add_argument("--queue")
    ap.add_argument("--facts")
    ap.add_argument("--lead", default="lead")
    ap.add_argument("--have", type=int, default=0)
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args(argv)
    kvl = None
    try:
        queue, facts = _load(a.queue) or [], _load(a.facts)
        kvl = kv_write_open.open_for_write("reentry-tick") if a.apply else kv_ledger.open_live("reentry-tick")      # row 2361: --apply moves stages: the Dum-E stage_sender
        if kvl is None:      # the tower client could not be loaded: NOT CHECKED printed, nothing opened
            return 2
        code, out = run_kv(kvl, queue, facts, a.lead, a.have, a.limit, apply=a.apply)
    except (OSError, ValueError, kv_ledger.NotChecked) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    finally:
        if kvl is not None:
            kvl.close()
    print(json.dumps(out, indent=1, sort_keys=True))
    return code


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("reentry_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
