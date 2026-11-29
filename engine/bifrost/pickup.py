"""P1 (row 1804, plan C4): the pickup order fills each lead to BASELINE tickets in Build. Pure and shadow: plan() only reports what it would enter; it reads no git, board or ledger and writes nothing.
The caller gives: builds {lead: count in Build, or None when not read}, queue [{ticket, lead}] in queue order, check(ticket) -> entry_check result dict (the entry check of the ticket).
A ticket whose check fails or raises is skipped, never forced. A lead that stays below BASELINE is in `shortfall` {lead: missing}; a count that was not read is "not checked", never 0."""
BASELINE = 10
NC = "not checked"


def plan(builds, queue, check):
    """-> {"entries": [{lead, ticket}], "skipped": [{ticket, lead, reason}], "shortfall": {lead: missing | "not checked"}}."""
    entries, skipped, short = [], [], {}
    for lead, n in builds.items():
        if not isinstance(n, int) or isinstance(n, bool):
            short[lead] = NC
            continue
        free = BASELINE - n
        for q in queue:
            if free <= 0:
                break
            if q.get("lead") != lead:
                continue
            t = q.get("ticket")
            try:
                got = check(t)
                passed = isinstance(got, dict) and got.get("result") == "pass"
                reason = NC if not isinstance(got, dict) else got.get("reason") or "failed"
            except Exception:      # a check that could not run is a skip: never forced
                passed, reason = False, NC
            if passed:
                entries.append({"lead": lead, "ticket": t})
                free -= 1
            else:
                skipped.append({"ticket": t, "lead": lead, "reason": reason})
        if free > 0:
            short[lead] = free
    return {"entries": entries, "skipped": skipped, "shortfall": short}
