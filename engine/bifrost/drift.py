"""P9b: the hourly drift check and the shadow verdict (Keeper off). Pure functions on plain data: no GitHub call, no ledger write, no clock (the caller gives `now`).
Direction (design, "The ledger"): the ledger decides and GitHub follows. A board that differs is FIXED (an order for Dum-E, with a unique key so a retry never doubles);
a GitHub fact the ledger never took in is TAKEN IN as a new event and alerted to Wanda; the ledger is never overwritten. A read that failed (None) is "NOT CHECKED",
never a pass. Dum-E does the reading and the writing; this module only compares.
LIMITS: a card that is not on the board yet gets one BOARD_SET order per field: Dum-E must add the card (not built here). The real board read (project #3, GraphQL then REST) and the GitHub read are the caller's part (Dum-E transport, P1); nothing here ran against a real board or Keeper."""
import json
import os
import re

from .common import OLD_STAGE_NAMES
from .dume import event_id
from .seed import STAGE_MAP

_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "rules", "transitions.json")
with open(_RULES, encoding="utf-8") as _f:
    STATUS = {k: v for k, v in json.load(_f)["states"].items() if k != "none"}      # ledger stage -> the board's Status text ("2" -> "2 Build")
DRILLS = ("release_cut", "force_push", "revert", "hand_merge")      # the plan: the 7 days include one of each (a drill if none occurs)
CLEAN_DAYS = 7
REAL_RELEASE = re.compile(r"^\d+(\.\d+)+$")      # 1.3, 1.3.6 ...: the same rule as the importer and the seed


def _hour(now):
    return int(now) // 3600


def board_release(v):
    """The board's Release names are 'v1.3.6'; the ledger's are '1.3.6' (lead, real read 27-11; owner to confirm they mean the same): one leading v is dropped before any compare."""
    t = str(v or "").strip()
    return t[1:] if t[:1] in ("v", "V") else t


ALIAS_REASON = "board old numbering (alias map)"
AMBIGUOUS_REASON = "ambiguous old stage"
_OLD_STATUS = re.compile(r"^\s*(\d+)\s+(.+?)\s*$")


# Old board names 0 to 4 -> the ledger stage, ONLY where the design supports it (docs/Bifrost 2.0 Framework Design.md, line numbers of the file at this commit):
#   0 Ticket review -> 0 Backlog: stage 0 holds the Ready check of the ticket body (lint + assessment), lines 22 to 44; the lite stage line has 0 Backlog (bifrost-lite-proposal-26-11.md line 6).
#   1 Not started -> 1 Ready for Build: stage 1 is the ticket waiting, nothing happens until the owner's pickup, lines 64 to 68.
#   2 Building -> 2 Build: stage 2 is the build loop, lines 93 to 97 (rules/transitions.json states "2": "2 Build").
# NOT aliased: 3 PR open (design line 115: the PR stays a draft while building, QA starts only at Ready for QA, so a PR open is not QA) and 4 In reads (P11-Q1 c is open).
OLD_0_4_ALIAS = {0: "0", 1: "1", 2: "2"}
OLD3_REASON = "old stage 3 PR open: the design keeps a draft PR in Build and starts QA at Ready for QA (design line 115), so no alias to 3 QA"
OLD4_REASON = "old stage 4, ruling open (P11-Q1 c)"
NOT_ON_BOARD_REASON = "not on board, issue state not checked"
CLOSED_REASONS = {"closed completed": "not on board: issue closed (completed)", "closed not_planned": "not on board: issue closed (not planned)"}


def old_status_alias(have, want):
    """The board keeps the OLD numbering (0 to 8) until the cutover. -> "alias" when `have` is an old-numbering status (number AND old name, common.OLD_STAGE_NAMES) of an old stage that the
    seed STAGE_MAP moves, and the new stage it maps to is the ledger's `want` text; "ambiguous" when the number is one the map moves but the name is neither the old name nor `want`
    (the code cannot say which numbering it is); else None (a real divergence). Old 5 and 6 both map to 4: both names are equal to the ledger's "4 Ready to Merge"."""
    m = _OLD_STATUS.match(str(have or ""))
    if m and int(m.group(1)) in OLD_STAGE_NAMES and int(m.group(1)) < 5 and m.group(2).lower() == OLD_STAGE_NAMES[int(m.group(1))].lower():
        old = int(m.group(1))
        if old in OLD_0_4_ALIAS:
            return "alias" if STATUS.get(OLD_0_4_ALIAS[old]) == want else None
        return "old_stage"      # 3 and 4: a diff with a reason (OLD3_REASON, OLD4_REASON)
    if not m or int(m.group(1)) not in STAGE_MAP:
        return None
    old = int(m.group(1))
    if m.group(2).lower() == OLD_STAGE_NAMES[old].lower():
        return "alias" if STATUS.get(str(STAGE_MAP[old])) == want else None
    return "ambiguous"


def board_vs_ledger(board, ledger, now, causes=None, issue_states=None):
    """board: {ticket: {"status", "release"}} or None (the read failed); ledger: {ticket: {"stage", "release", "seq"}}.
    causes: {ticket: text} a PROVEN reason a card is not on the board; only a ticket named there gets an explained not_on_board line.
    issue_states: {ticket: "closed <stateReason or no reason>" | "open"} the GitHub issue state; a closed issue leaves the project board, so any CLOSED one explains not_on_board (the reason text gives the stateReason); open or no state stays unexplained.
    -> {"checked", "diffs", "fixes": [board write orders], "alerts": [...], "log": [one line per diff]}. The ledger decides: only the board is changed."""
    if board is None:
        return {"checked": False, "diffs": None, "fixes": [], "alerts": [], "log": [{"line": "NOT CHECKED: the board could not be read, no drift check this hour"}]}
    fixes, alerts, log, diffs = [], [], [], []
    for ticket, row in sorted(ledger.items()):
        card = board.get(ticket)
        want = {"status": STATUS.get(row["stage"]), "release": row.get("release")}
        if card is None and any(want[f] is not None for f in want):      # the card is not in the board read at all (a blank field on a present card is a status/release diff)
            cause = (causes or {}).get(ticket)
            state = (issue_states or {}).get(ticket)
            reason, explained = ("not on board: " + cause, True) if cause else (CLOSED_REASONS.get(state) or "not on board: issue closed (%s)" % state[7:].replace("_", " "), True) if str(state).startswith("closed") else ("not on board, issue open", False) if state == "open" else (NOT_ON_BOARD_REASON, False)
            key = f"drift:{ticket}:card:not_on_board:{row.get('seq')}:{_hour(now)}"
            for field in ("status", "release"):
                if want[field] is not None:
                    key_f = f"drift:{ticket}:{field}:{want[field]}:{row.get('seq')}:{_hour(now)}"
                    diffs.append({"ticket": ticket, "field": field, "board": None, "ledger": want[field]})
                    fixes.append({"kind": "BOARD_SET", "ticket": ticket, "field": field, "value": ("v" + want[field]) if field == "release" else want[field], "key": key_f})
            log.append({"key": key, "ticket": ticket, "field": "card", "board": None, "ledger": want["status"], "action": "board fixed", "kind": "not_on_board", "reason": reason,
                        "explained": explained, "hour": _hour(now)})
            continue
        if card is None:      # nothing to put on the board (no board text for the stage, no release): no card is no diff
            continue
        for field in ("status", "release"):
            have = card.get(field)
            if field == "release":
                have = board_release(have) or None
            if want[field] is None or have == want[field]:
                continue
            kind, reason = field, "board differs from ledger"
            if field == "status":
                al = old_status_alias(have, want[field])
                if al == "alias":
                    log.append({"key": f"drift:{ticket}:status:alias:{want[field]}:{row.get('seq')}:{_hour(now)}", "ticket": ticket, "field": field, "board": have, "ledger": want[field], "action": "no order (board untouched until cutover)",
                                "kind": "status_alias", "reason": ALIAS_REASON, "explained": True, "hour": _hour(now)})
                    continue
                if al == "ambiguous":
                    kind, reason = "status_ambiguous", AMBIGUOUS_REASON
                if al == "old_stage":
                    kind, reason = "status_old_stage", OLD3_REASON if have.strip().startswith("3") else OLD4_REASON
            key = f"drift:{ticket}:{field}:{want[field]}:{row.get('seq')}:{_hour(now)}"      # same drift in the same hour = one write (a retry); a card moved back later is fixed again (next hour, new key)
            diffs.append({"ticket": ticket, "field": field, "board": have, "ledger": want[field]})
            fixes.append({"kind": "BOARD_SET", "ticket": ticket, "field": field, "value": ("v" + want[field]) if field == "release" else want[field], "key": key})
            log.append({"key": key, "ticket": ticket, "field": field, "board": have, "ledger": want[field], "action": "board fixed", "kind": kind, "reason": reason, "explained": False, "hour": _hour(now)})
    for ticket in sorted(set(board) - set(ledger)):
        if not REAL_RELEASE.match(board_release((board[ticket] or {}).get("release"))):
            continue                                      # owner 27-11 09:46: a card with no real release (blank, backlog) is not tracked by the ledger: no alert
        alerts.append({"to": ["Wanda"], "ticket": ticket, "key": f"drift:{ticket}:no-ledger-row", "why": "a board card has no ledger row: left as it is, a person must look"})
        log.append({"key": f"drift:{ticket}:no-ledger-row", "ticket": ticket, "field": "card", "board": board[ticket].get("status"), "ledger": None, "action": "alert", "kind": "no_ledger_row", "reason": "a board card has no ledger row", "explained": False, "hour": _hour(now)})
    return {"checked": True, "diffs": diffs, "fixes": fixes, "alerts": alerts, "log": log}


def missing_events(facts, taken, now):
    """facts: GitHub facts read since the last good read, [{"source", "source_id", "ticket", ...}] or None (the read failed); taken: the set of event ids in the ledger.
    -> {"checked", "take_in": [facts to take in as new events, in order], "alerts": [to Wanda]}. A fact whose id (source + source id) is held is not touched."""
    if facts is None:
        return {"checked": False, "take_in": [], "alerts": [], "line": "NOT CHECKED: GitHub could not be read, no catch-up this hour"}
    new, seen = [], set()
    for f in facts:      # a fact listed twice in one read is taken in once
        if event_id(f) not in taken and event_id(f) not in seen:
            seen.add(event_id(f))
            new.append(f)
    return {"checked": True, "take_in": new, "alerts": [{"to": ["Wanda"], "event_id": event_id(f), "ticket": f.get("ticket"), "why": "GitHub held an event the ledger never took in"} for f in new]}


def shadow_compare(shadow, keeper, known=None):
    """shadow: {ticket: stage the new engine computed from the shadow events}; keeper: {ticket: stage Keeper left in the live ledger}; known: {ticket: reason} for a
    difference with a stated cause (a Keeper gap, duty 5, 9 or 11, a collector bug, GitHub lag). -> one entry per difference; no reason = unexplained."""
    known = known or {}
    out = []
    for t in sorted(set(shadow) | set(keeper)):
        a, b = shadow.get(t), keeper.get(t)
        if a != b:
            out.append({"ticket": t, "shadow": a, "keeper": b, "reason": known.get(t, "unexplained"), "explained": t in known})
    return out


def shadow_verdict(days):
    """days: [(date, number of unexplained diffs, set of drills seen that day)] oldest first. Pass: the last 7 days are all clean AND every drill was seen in them.
    One unexplained diff restarts the count (clean_days counts the days since the last bad one)."""
    run = []      # the days since the last unexplained diff
    for _, n, drills in days:
        run = [] if n else run + [set(drills)]
    clean, seen = len(run), set().union(*run[-CLEAN_DAYS:]) if run else set()      # the drills count only from the LAST 7 days of the clean run
    missing = [d for d in DRILLS if d not in seen]
    return {"pass": clean >= CLEAN_DAYS and not missing, "clean_days": clean, "missing_drills": missing}
