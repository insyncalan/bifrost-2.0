"""Row 1974 (V1 gap P-pickup-path): the per-lead target of 10 in Build and the shortfall, as report lines. Pure: plain values in, strings out; nothing is read, written, sent or timed here.

    per_lead_lines({lead: tickets in Build}) -> ["Cap: 7 of 10 in Build, short by 3", ...], one line per build lead

A lead whose count was not read (missing, not a whole number, negative) is "not checked", never a shortfall of 10."""

# The 10 tickets each lead holds in Build (P1 Done-when). One named constant; no rule file holds this number today (NOT CHECKED beyond the P1 Done-when text), and none is added here.
PER_LEAD_BUILD_TARGET = 10

# The three build leads, as the standing rule lists them (Row 1974 ruling). The code held no list before this row.
BUILD_LEADS = ("Cap", "Banner", "Stark")

NC = "not checked"


def _count(have):
    return have if isinstance(have, int) and not isinstance(have, bool) and have >= 0 else None


def shortfall(have, target=PER_LEAD_BUILD_TARGET):
    """target minus have, never below 0 (0 is 0); None when the count was not read."""
    have = _count(have)
    return None if have is None else max(0, target - have)


def per_lead_lines(ledger_state, leads=BUILD_LEADS, target=PER_LEAD_BUILD_TARGET):
    """One line per lead: "Cap: 7 of 10 in Build, short by 3"; at or over the target "short by 0". An unread count: "Cap: not checked: the Build count of this lead was not read"."""
    state = ledger_state if isinstance(ledger_state, dict) else {}
    out = []
    for lead in leads:
        have = _count(state.get(lead))
        if have is None:
            out.append("%s: %s: the Build count of this lead was not read" % (lead, NC))
        else:
            out.append("%s: %d of %d in Build, short by %d" % (lead, have, target, shortfall(have, target)))
    return out
