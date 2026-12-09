"""kv_pickup_plan: the PURE planning of the pick-up path on KV rows. Plain dicts in, plain dicts out: no store, no file, no clock, no network.

rows   {ticket text: KV row dict} (the ITEMS bucket as read; fields stage, sub_state, ready_hash, entry_head, ...)
queue  ["1388", ...] ranked list, top first (or None)
checks {ticket: entry check result dict {"result": "pass"|"fail", "failing": [...]}} (or missing: not checked)

A ticket that fails, is skipped or is not checked is SKIPPED with its reason and the plan goes on with the next one: one bad row never blocks the queue. (A not checked ticket still counts in the queue walk of the tickets behind it: pickup_path leaves a planned ticket out of `passed` unless it passed or truly failed.)
"""
import re
from bifrost import kv_ledger, pickup
from bifrost.entry_check import claim_count      # row 2188: the ONE count of the claim list (re-exported here)

NC_READY = "NOT CHECKED: the KV row has no ready_hash"
NC_HEAD = "NOT CHECKED: the KV row has no entry_head"
NC_BAD_HEAD = "NOT CHECKED: the KV row entry_head is not a full 40-hex lowercase sha"      # row 2154
NC_STOP_CLAIM = "NOT CHECKED: stopped: the claim lead was not read or is not one name"
NC_STOP_OWNER = "NOT CHECKED: stopped: the KV row has no owner, only the owner may re-enter this ticket"
NC_CLAIM_COUNT = "NOT CHECKED: the claim names the same lead more than once, it must name one"
NC_STOP_FIELD = "NOT CHECKED: stopped: the `stopped` field of the KV row is malformed (needs at, reason, by)"


def stop_state(row):
    """PURE. None when the row has no `stopped` field (or it is null); 'ok' for a well-formed stop (at is a number, reason and by are set); 'bad' for any other present value."""
    if not isinstance(row, dict) or row.get("stopped") is None:
        return None
    s = kv_ledger.stopped_of(row)
    if s is None or isinstance(s["at"], bool):
        return "bad"
    try:
        int(s["at"])
    except (TypeError, ValueError, OverflowError):
        return "bad"
    return "ok"


# Row 2188: the leads that may claim a row, in lower case, kept in ONE place (a change to it is the Product Manager's line).
ROSTER = ("cap", "banner", "stark", "parker", "wanda")


def on_roster(name):
    """PURE (row 2188). True when `name` is text that is, compared stripped and in lower case, one of ROSTER."""
    return isinstance(name, str) and name.strip().lower() in ROSTER


def roster_name(name):
    """PURE (row 2188). The lower-case roster name for a text that is on the roster, else `name` unchanged (the order goes to the lower-case name)."""
    return name.strip().lower() if on_roster(name) else name


def claim_lead(owners):
    """PURE. The one claim lead: the only entry of `owners` (claim_count 1), when it is one name (owner_name); else None (unread, blank, malformed or named more than once, row 2188)."""
    if claim_count(owners) == 1 and owner_name(owners[0]) is not None:
        return owners[0]
    return None


def owner_name(v):
    """PURE (row 2131). The stripped owner when `v` is one name, else None: text, 1 to 64 ASCII chars, no whitespace or control character inside, not starting with '-'."""
    s = v.strip() if isinstance(v, str) else ""
    return s if s and len(s) <= 64 and s.isascii() and s.isprintable() and not any(c.isspace() for c in s) and not s.startswith("-") else None


def stopped_gate(row, owners, caller):
    """PURE. The lead tie of a stopped ticket: None when the row is not stopped, else {"line": the words of the skip line, "allow": True only for the claim lead, "refused": True when the line is a refusal of a lead}.
    A malformed stop wins over a bad claim; the lead is compared as exactly the same text with `caller`."""
    st = stop_state(row)
    if st is None:
        return None
    if st == "bad":
        return {"line": NC_STOP_FIELD, "allow": False, "refused": False}
    lead = claim_lead(owners)
    if lead is None:
        return {"line": NC_STOP_CLAIM, "allow": False, "refused": False}
    if not on_roster(lead):
        return {"line": NC_ROSTER, "allow": False, "refused": False}
    if caller != lead:
        return {"line": "stopped: only the claim lead %s may re-enter this ticket (caller %s)" % (lead, caller), "allow": False, "refused": True}
    if row_stage(row)[0] == 1:      # row 2188: a stopped stage-1 row is re-entered only by its owner; another owner or none is NOT CHECKED, naming the owner
        owner = row_field(row, "owner")
        if owner is None or (isinstance(owner, str) and not owner.strip()):
            return {"line": NC_STOP_OWNER, "allow": False, "refused": False}
        if owner_name(owner) is None:
            return {"line": NC_OWNER_TYPE, "allow": False, "refused": False}
        if owner.strip().casefold() != lead.strip().casefold():
            return {"line": "NOT CHECKED: stopped: the KV row owner is %s, only the owner may re-enter this ticket" % owner.strip(), "allow": False, "refused": False}
    return {"line": "stopped: claim lead %s" % lead, "allow": True, "refused": False}


NC_OWNER = "NOT CHECKED: the KV row has no owner, the claim lead was not compared"
NC_OWNER_TYPE = "NOT CHECKED: owner is not a name"
NC_ROSTER = "NOT CHECKED: the claim lead is not on the roster"


def single_name(s):
    """PURE (row 2162). True for a text of 1..64 printable ASCII characters (no look-alike letters or dashes) with no whitespace in it or around it, not starting with "-" (a zero-width or format character is not printable)."""
    return isinstance(s, str) and s.isascii() and 0 < len(s) <= 64 and s.isprintable() and not any(c.isspace() for c in s) and not s.startswith("-")


def owner_gate(row, owners):
    """PURE, reads only (row 1940). The tie of a stage-1 ticket that is not stopped: None when the claim is not one lead (the entry check owns that) or the row owner is the claim lead; else {"line", "allow"}:
    a row with no owner (missing, None, blank) -> NC_OWNER, allow True (never a block); an owner (or a claim entry) that is not text -> NC_OWNER_TYPE, allow False (row 2055); another owner -> 'claim lead <lead> is not the KV row owner <owner>', allow False. Names are compared after strip and casefold."""
    lead = claim_lead(owners)
    if lead is None:
        if claim_count(owners) and claim_count(owners) > 1 and all(isinstance(o, str) for o in owners) and len(set(owners)) == 1 and owner_name(owners[0]) is not None:      # row 2188: the same lead twice is not one lead (two different names are the entry check's)
            return {"line": NC_CLAIM_COUNT, "allow": False}
        if isinstance(owners, list) and any(not isinstance(o, str) or not o.strip() or owner_name(o) is None for o in owners):      # row 2055: a claim owner that is not a name cannot be read: no pick; row 2162: a blank one neither
            return {"line": NC_OWNER_TYPE, "allow": False}
        return None
    if not single_name(lead):      # row 2162: a lead with a space or a control character in it (or around it) is not one name: no pick, whatever the KV owner is
        return {"line": NC_OWNER_TYPE, "allow": False}
    if not on_roster(lead):      # row 2188: a lead that is not on the roster picks nothing, whatever the KV owner is (even none)
        return {"line": NC_ROSTER, "allow": False}
    owner = row_field(row, "owner")
    if owner is not None and not isinstance(owner, str):      # row 2055: a wrong-type owner is not "no owner": skip, no write
        return {"line": NC_OWNER_TYPE, "allow": False}
    if owner is None or not owner.strip():
        return {"line": NC_OWNER, "allow": True}
    if owner_name(owner) is None:      # row 2131 read 2: a KV owner that is not one name is never printed (it could forge a line)
        return {"line": NC_OWNER_TYPE, "allow": False}
    if owner.strip().casefold() == lead.strip().casefold():
        return None
    return {"line": "claim lead %s is not the KV row owner %s" % (lead, owner), "allow": False}


def row_stage(row):
    """(engine stage, provisional, reason): reason is None when the stage is known, else why it is not checked. A missing row is (None, False, reason)."""
    if not isinstance(row, dict):
        return None, False, "not checked: no row in the KV"
    try:
        s, prov = kv_ledger.engine_view(row)
    except kv_ledger.NotChecked as e:      # row 1878 step 6b: an old-numbering row or a stage 7/8 is refused by engine_view
        return None, False, "not checked: %s" % e
    if s is None:
        return None, False, "not checked: KV stage %r with sub_state %r is not in the stage rules" % (row.get("stage"), row.get("sub_state"))      # also a stage outside 0..8
    return s, prov, None


def row_field(row, name):
    """A row field, or None when the row or the field is missing or empty."""
    v = row.get(name) if isinstance(row, dict) else None
    return v if v not in (None, "") else None


def p_key(v):
    """Sort key of a p value: P0..P3 -> 0..3; anything else (missing, malformed) -> 4, after P3."""
    return kv_ledger.P_VALUES.index(v) if isinstance(v, str) and v in kv_ledger.P_VALUES else len(kv_ledger.P_VALUES)


def order(tickets, queue, stopped=(), p=None, rank=None):
    """The tickets in the order of pickup.reentry_queue(stopped, queue) (stopped tickets first, then the queue; the one order of the pickup); a ticket outside it goes after, in the order given.
    p {ticket: 'P0'..'P3'} and rank {ticket: int >= 0} (row 2045), either optional: when one of them is given the order is stopped first (oldest stop first, as above), then p (P0 first; no or bad p after P3), then rank (lower first; no or bad rank after the ranked ones), then ticket number. Without p and rank the order is the one above, unchanged."""
    ts = list(dict.fromkeys(str(t) for t in tickets))
    full = pickup.reentry_queue([(str(t), w) for t, w in stopped], [str(q) for q in (queue or [])])
    want = set(ts)
    ranked = [t for t in dict.fromkeys(full) if t in want]
    if not p and not rank:
        return ranked + [t for t in ts if t not in set(ranked)]
    p, rank = p or {}, rank or {}
    first = [t for t in dict.fromkeys(str(s[0]) for s in sorted(stopped, key=lambda kv: (kv[1], kv[0]))) if t in want]
    rest = [t for t in ts if t not in set(first)]

    def key(t):
        r = rank.get(t)
        r = r if isinstance(r, int) and not isinstance(r, bool) and r >= 0 else None
        n = int(t) if t.isascii() and t.isdigit() else None
        return (p_key(p.get(t)), r is None, r or 0, n is None, n or 0, t)
    return first + sorted(rest, key=key)


def over_limit(picked, limit):
    """True when `picked` already fills the free slots (limit None = no limit). A skipped row never used a slot."""
    return limit is not None and picked >= limit


def skip_lines(skipped):
    """One line per skipped row: 'skipped <ticket>: <reason>'."""
    return ["skipped %s: %s" % (s["ticket"], s["reason"]) for s in skipped]


def queue_top_note(rows, queue, passed=(), failed=()):
    """PURE. 'NOT CHECKED: queue top: read of ticket T failed' when, walking the queue in order past the `passed` tickets, the first ticket in `failed` comes before any eligible entry; else None."""
    if not isinstance(queue, list):
        return None
    for x in queue:
        x = str(x)
        if x in passed:
            continue
        if x in failed:
            return "NOT CHECKED: queue top: read of ticket %s failed" % x
        if row_stage(rows.get(x))[0] in (None, 1):
            return None
    return None


def queue_top(rows, queue, passed=(), failed=()):
    """The first ticket of the queue that is in stage 1 (or has no row), leaving out the tickets in `passed` (already planned: picked or skipped). None without a queue.
    A ticket in `failed` (its key could not be read) met before an eligible one makes the top NOT CHECKED: None (queue_top_note says why). A failed key after the first eligible entry does not matter."""
    if not isinstance(queue, list):
        return None
    for x in queue:
        x = str(x)
        if x in passed:
            continue
        if x in failed:
            return None
        s = row_stage(rows.get(x))[0]
        if s in (None, 1):
            return x
    return None


def hash_state(row, override, now):
    """'match' | 'mismatch' | 'not checked: <why>' for the ready hash against the hash of the body now. `override` (explicit hash from the inputs) wins over the row's ready_hash."""
    ready = override if override else row_field(row, "ready_hash")
    if ready is None:
        return "not checked: " + NC_READY
    if now is None:
        return "not checked: no body for the ticket"
    return "match" if ready == now else "mismatch"


def head_unchecked(ticket, row_head, entry_head):
    """Row 2236. None when the row head equals the entry_head (both already full 40-lowercase-hex text), else the one NOT CHECKED line naming the ticket and both heads (or which side is unreadable). Nothing is guessed from the other side; a newer row head is a mismatch too."""
    if not (isinstance(row_head, str) and re.fullmatch(r"[0-9a-f]{40}", row_head)):
        return "NOT CHECKED: ticket %s: the KV row field head is missing or not a full 40-hex lowercase sha (head %r, entry_head %r), not picked" % (ticket, row_head, entry_head)
    if row_head != entry_head:
        return "NOT CHECKED: ticket %s: the KV row field head %s differs from the field entry_head %s, not picked" % (ticket, row_head, entry_head)
    return None


def plan_row(ticket, row, check, hashes_ok_note=None):
    """The plan of one ticket: {ticket, stage, action, reason?, not_checked?}. action: 'pick' (stage 1 and the entry check passed), 'resume' (stage 2 with an entry_head: branch order only), 'skip'."""
    out = {"ticket": ticket}
    s, prov, why = row_stage(row)
    if s is None:
        out.update(stage=None, action="skip", reason=why)
        return out
    pv = " (provisional)" if prov else ""
    out.update(stage=s, provisional=prov)
    if s == 2:
        head = row_field(row, "entry_head")
        if head is None:
            out.update(action="skip", reason="stage 2, the entry check head: " + NC_HEAD, not_checked=[NC_HEAD])
        elif not (isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head)):      # row 2154: this row only, no branch order
            out.update(action="skip", reason="stage 2, the entry check head: " + NC_BAD_HEAD, not_checked=[NC_BAD_HEAD])
        elif isinstance(row, dict) and "head" in row and (nc := head_unchecked(ticket, row["head"], head)):      # row 2236: the row head is compared with the entry_head of the same row
            out.update(action="skip", reason="stage 2, the entry check head: " + nc, not_checked=[nc])
        else:
            out.update(action="resume", head=head, reason="branch order only: the pickup and the entry check are already recorded")
        return out
    if s != 1:
        out.update(action="skip", reason="stage %s%s, not 1" % (s, pv))
        return out
    nc = []
    if row_field(row, "ready_hash") is None and not hashes_ok_note:
        nc.append(NC_READY)
    if nc:
        out["not_checked"] = nc
    if not isinstance(check, dict) or "result" not in check:
        out.update(action="skip", reason="not checked: no entry check result")
    elif check["result"] == "pass":
        out["action"] = "pick"
    else:
        f = "; ".join("%s: %s" % (x.get("check"), x.get("why")) for x in check.get("failing") or [] if isinstance(x, dict))
        out.update(action="skip", reason="entry check failed (%s)%s" % (check.get("reason"), (": " + f) if f else ""))
    return out


def plan(rows, tickets, checks, queue=None, overrides=None, limit=None, stopped=()):
    """-> {"order": [tickets in queue order], "picked": [...], "resumed": [...], "skipped": [{ticket, reason}], "rows": [plan_row...]}.
    overrides: {ticket: hash} explicit ready hashes from the inputs (they count as the ready hash of the row for the 'not checked' note)."""
    overrides = overrides or {}
    out = {"order": order(tickets, queue, stopped), "picked": [], "resumed": [], "skipped": [], "rows": []}
    for t in out["order"]:
        r = plan_row(t, rows.get(t), (checks or {}).get(t), hashes_ok_note=overrides.get(t))
        if r["action"] == "pick" and over_limit(len(out["picked"]), limit):
            r.update(action="skip", reason="not picked: no free slot (limit %s)" % limit)
        out["rows"].append(r)
        if r["action"] == "pick":
            out["picked"].append(t)
        elif r["action"] == "resume":
            out["resumed"].append(t)
        else:
            out["skipped"].append({"ticket": t, "reason": r["reason"]})
    out["skipped_lines"] = skip_lines(out["skipped"])
    out["exit"] = 2 if out["rows"] and not (out["picked"] or out["resumed"]) else 0
    return out
