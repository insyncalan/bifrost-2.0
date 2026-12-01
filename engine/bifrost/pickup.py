"""P1 (plan C4, AP1-AP5): pickup under the standing order fills each lead to the limit (10) in Build. Shadow only: a pure function that returns what it would do; nothing is sent, read or written here, the caller applies it.

    pickup_plan(ledger_state, leads, queue, limit, entry_ok) -> {"entries": [(lead, ticket)], "shortfall": [(lead, have, need, reason)], "skipped": [(ticket, [failing check names])]}

ledger_state: {lead: tickets in Build}; a lead missing from it is "not checked", never counted as 0. queue: ticket ids in queue order. entry_ok(ticket, lead) -> an entry_check result
({"result": "pass"|"fail", "failing": [{"check", ...}]}); a ticket that fails, or whose check raises, is skipped (listed with its codes), never forced.
A ticket enters once per sweep, for one lead only. A lead at or over the limit gets nothing; below it, one entry per free slot while enterable tickets remain."""

NC = "not checked"


def _lead_name(lead):
    return NC + ": the claim lead was not read" if lead is None else "a stopped ticket re-enters only for its claim lead " + str(lead)


def pickup_plan(ledger_state, leads, queue, limit=10, entry_ok=None, stopped_leads=None):
    """stopped_leads (optional) {stopped ticket: claim lead or None}: a ticket in it is stopped and is entered only for its claim lead (exact text); None = not checked. Without it nothing changes."""
    entries, shortfall, skipped, used = [], [], [], set()
    sl = stopped_leads if isinstance(stopped_leads, dict) else {}
    seen_skip = set()
    state = ledger_state if isinstance(ledger_state, dict) else {}
    for lead in leads:
        have = state.get(lead)
        if not isinstance(have, int) or isinstance(have, bool):
            shortfall.append((lead, None, None, NC + ": the Build count of this lead was not read"))
            continue
        need = limit - have
        if need <= 0:
            continue
        got = 0
        for t in queue:
            if got >= need:
                break
            if t in used:
                continue
            try:
                r = entry_ok(t, lead)
                passed = r is True or (isinstance(r, dict) and r.get("result") == "pass")
                codes = [] if passed else [str(f.get("check")) for f in (r.get("failing") or []) if isinstance(f, dict)] if isinstance(r, dict) else []
            except Exception as e:     # a check that could not run is a skip, never an entry
                passed, codes = False, [NC + ": " + type(e).__name__]
            if t in sl and (lead != sl[t] or not passed):
                passed, codes = False, codes + [_lead_name(sl[t])]
            if not passed:
                if t not in seen_skip:
                    seen_skip.add(t)
                    skipped.append((t, codes))
                continue
            used.add(t)
            if t in sl:     # only a stopped ticket can have been listed for another lead first; without a claim map the list is left as it was
                skipped[:] = [x for x in skipped if x[0] != t]
            entries.append((lead, t))
            got += 1
        if got < need:
            shortfall.append((lead, have, need - got, "no enterable ticket in the queue" if queue else "the queue is empty"))
    for t in queue:     # a stopped ticket whose own lead was never asked (full, count not read) is still listed, once, naming that lead
        if t in sl and t not in used and t not in seen_skip:
            seen_skip.add(t)
            skipped.append((t, [_lead_name(sl[t])]))
    return {"entries": entries, "shortfall": shortfall, "skipped": skipped}


def reentry_queue(stopped, queue):
    """Row 1812 (plan C12): the pickup queue with the stopped tickets of one lead first, oldest stop first, then the Ready queue (a ticket in both appears once, at its stopped place).
    stopped: [(ticket, time of BUILD_STOPPED)] or [(ticket, time, claim lead)] (the lead is not used here; the caller builds pickup_plan's stopped_leads from it) as red_marker.stopped_tickets gives it. Pure; pickup_plan then enters each one whose own entry check passes and skips the rest with their
    failing check names, so a stopped ticket is never forced and back_move stays for operator repair only. The limit and the entry facts are not touched here."""
    first = [e[0] for e in sorted(stopped, key=lambda kv: (kv[1], kv[0]))]
    return first + [t for t in queue if t not in set(first)]


def digest_lines(plan):
    """One line per lead that stays below the limit, e.g. "Stark: 7 of 10 in Build, short by 3 (the queue is empty)". A lead whose count was not read: "Stark: not checked (...)"."""
    out = []
    for lead, have, short, why in plan["shortfall"]:
        if have is None:
            out.append("%s: %s" % (lead, why))
        else:
            now = have + sum(1 for l, _ in plan["entries"] if l == lead)      # the entries of this sweep count: "of" is the limit, not have + short
            out.append("%s: %d of %d in Build, short by %d (%s)" % (lead, now, now + short, short, why))
    return out
