"""V3 acceptance, piece (a): the judge of one ticket's run Backlog -> Released. PURE: no I/O, no clock (read_at is passed in and only echoed back).
check(ticket, ledger_events, board_rows, notifier_events, messages, read_at=None) -> {ticket, read_at, moves, person_messages, failure_notified, verdict, why}.
Shapes are the real ones (all JSON-decoded dicts):
 ledger_events  = event_log rows (ledger.py:119-123): ticket, seq, kind, stage (engine number 0..6), source, role, result. 4R is stage 4 (ledger.stage_of, ledger.py:26).
 board_rows     = outbox rows of kind BOARD_SET (board_queue.py:22): ticket, kind, payload {field: 'status', value: <board text>}, idem_key 'BOARD_SET:<ticket>:status:seq<N>'. The move is on the board when the row of that seq carries board_queue.status_text(stage).
 notifier_events= outbox rows of kind NOTIFY (notifier.py, notify()): ticket, kind, payload {lead, reason, deadline}, status 'sent'|'pending'.
 messages       = person messages about tickets: [{ticket, ...}]. NO shape exists in the engine for them; this module only reads the ticket field.
A fact that is None was not read: that item is NOT CHECKED and the verdict is never PASS. A fact that was read and is wrong gives FAIL."""
import json
import math
import re

from . import board_queue

NC = "NOT CHECKED"
PATH = (0, 1, 2, 3, 4, 5, 6)
HAND_SOURCES = ("back-move", "forward-move")      # back_move.py SOURCE / FWD_SOURCE (the sources of a move made by hand)
PERSON_ROLES = ("Alan", "Jarvis", "Wanda")        # roles.py LEDGER_ROLES: the three that are people
FAIL_RESULT = "fail"                              # ledger.py RESULTS
KNOWN_RESULTS = ("pass", "fail", "not checked")   # ledger.py RESULTS without None (None is the default word of an event the runner did not read)
_DIGITS = re.compile(r"[0-9]+")                   # ASCII digits only: str.isdigit() accepts other scripts
_WS = " \t\r\n\f\v"
_MAX_DIGITS = 18                                  # a ticket id with more digits is not a ticket id: NOT CHECKED


def _payload(row):
    p = row.get("payload")
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except ValueError:
            return {}
    return p if isinstance(p, dict) else {}


def _lead_ok(x):
    """A lead is a non-blank text that is not '0'. '', ' ', '0', False, 0, None are no lead."""
    return isinstance(x, str) and x.strip() not in ("", "0")


def _norm(label, rows, why):
    """(rows, bad). None stays None (not read, handled by the caller). A list of dicts passes. Anything else (not a list, or an item that is not a dict) is NOT CHECKED: returns (None, True) and adds a why line."""
    if rows is None:
        return None, False
    if not isinstance(rows, list):
        why.append(NC + ": %s are not a list" % label)
        return None, True
    if any(not isinstance(r, dict) for r in rows):
        why.append(NC + ": %s have an item that is not a dict" % label)
        return None, True
    return rows, False


def _one(x):
    """One scalar ticket form -> canonical digit string, or None when it cannot be decided. No recursion, no str() of an unbounded value."""
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        if x < 0 or x.bit_length() > 62:
            return None
        t = str(x)
        return t if len(t) <= _MAX_DIGITS else None      # the same digit limit as a string: a 19-digit int (up to 62 bits) is not decidable either
    if isinstance(x, float):
        if not math.isfinite(x) or not x.is_integer() or abs(x) >= 2 ** 53 or x < 0:
            return None
        return str(int(x))
    if isinstance(x, str):
        t = x.strip(_WS)
        if t.startswith("#"):
            t = t[1:]
        if not _DIGITS.fullmatch(t):
            return None
        t = t.lstrip("0") or "0"
        return t if len(t) <= _MAX_DIGITS else None
    return None


def norm_ticket(x):
    """The ticket of a message, normalised ONCE: whitespace around, one leading '#', leading zeros, an integer-valued float, a one-element list of those -> the digit string. Anything else (None, bool, NaN, nested list, list of two, letters, huge int, any depth of list) -> None = cannot be decided."""
    if isinstance(x, list):
        if len(x) != 1 or isinstance(x[0], (list, tuple, dict)):
            return None
        x = x[0]
    return _one(x)


def _plain(x):
    """str(x) for the exact-match of the ledger, board and notifier rows. The type and the size are tested BEFORE any str(): a list, dict, tuple, other object or an int over 62 bits gives None (cannot be decided). No recursion, no int-digit limit is reached."""
    if isinstance(x, str):
        return x
    if x is None or isinstance(x, (bool, float)):
        return str(x)                   # bounded text
    if isinstance(x, int):
        return str(x) if x.bit_length() <= 62 else None
    return None


def _mine(rows, ticket):
    return [r for r in rows if isinstance(r, dict) and _plain(r.get("ticket")) == ticket]


def _split_messages(messages, ticket):
    """(for this ticket, number that cannot be decided). A message for another ticket is in neither."""
    mine, undecided = [], 0
    want = norm_ticket(ticket)
    for m in messages:
        if _plain(m.get("ticket")) == ticket:      # the exact string, as before
            mine.append(m)
            continue
        if want is None:                           # the judge's own ticket is no number (an id like 'T9'): only the exact string is FOR it, as before
            continue
        n = norm_ticket(m.get("ticket"))
        if n is None:
            undecided += 1
        elif n == want:
            mine.append(m)
    return mine, undecided


def _board_has(board, ticket, seq, stage):
    """True: the order of this seq carries the board text of the stage. False: no such order (or another text). None: not read."""
    if board is None:
        return None
    key = "BOARD_SET:%s:status:seq%d" % (ticket, seq)
    want = board_queue.status_text(stage, None)
    for r in _mine(board, ticket):
        if r.get("kind") == "BOARD_SET" and r.get("idem_key") == key:
            p = _payload(r)
            return p.get("field") == "status" and p.get("value") == want
    return False


def check(ticket, ledger_events, board_rows, notifier_events, messages, read_at=None):
    ticket = _plain(ticket)
    if ticket is None:
        return {"ticket": None, "read_at": read_at, "moves": [], "person_messages": [], "failure_notified": NC, "verdict": NC, "why": [NC + ": the ticket is not a usable value"]}
    why, fail = [], False
    moves, hand = [], []
    ledger_events, l_bad = _norm("ledger events", ledger_events, why)
    board_rows, b_bad = _norm("board rows", board_rows, why)
    notifier_events, n_bad = _norm("notifier events", notifier_events, why)
    messages, m_bad = _norm("messages", messages, why)
    if ledger_events is None:
        if not l_bad:
            why.append(NC + ": ledger events were not read")
        evs = None
    else:
        evs = sorted(_mine(ledger_events, ticket), key=lambda e: e["seq"] if isinstance(e.get("seq"), int) and not isinstance(e.get("seq"), bool) else 10 ** 12)
        if any(not isinstance(e.get("seq"), int) or isinstance(e.get("seq"), bool) for e in evs):
            why.append(NC + ": a ledger event of the ticket has no whole seq")
            evs = None
    if board_rows is None and not b_bad:
        why.append(NC + ": board rows were not read")
    if evs is not None:
        if not evs:
            why.append("FAIL: no ledger event for the ticket")
            fail = True
        else:
            if evs[0].get("stage") != 0:
                why.append("FAIL: the first ledger event is at stage %r, not 0 (Backlog)" % (evs[0].get("stage"),))
                fail = True
            seen, cur, prev = {}, None, None      # stage -> the first event that entered it from the stage before; prev = the event before
            for e in evs:
                st = e.get("stage")
                if not isinstance(st, int) or isinstance(st, bool):
                    why.append(NC + ": a ledger event has a stage that is not a whole number")
                    continue
                if st not in PATH:
                    why.append("FAIL: stage %d is outside 0..6" % st)
                    fail = True
                    continue
                if cur is not None and st != cur:
                    if st == cur + 1 and st not in seen:
                        seen[st] = e
                    else:
                        extra = {"from": cur, "to": st, "in_ledger": True, "in_board": _board_has(board_rows, ticket, e["seq"], st)}
                        moves.append(extra)
                        why.append("FAIL: a move %d -> %d is not the next stage" % (cur, st))
                        fail = True
                elif st != 4 and cur is not None and st == cur and (st in seen or st == 0):      # the same entered stage twice in a row, whatever kind, source, role or result (4/4R exempt). A stage never entered from the one before (0,2,2) stays one skip failure: test_repeat_stage_is_not_a_move_but_skip_is asserts that exact list
                    why.append("FAIL: the move %d -> %d is repeated (seq %r after seq %r)" % (st - 1, st, e["seq"], prev["seq"]) if st else "FAIL: stage 0 is entered twice (seq %r after seq %r)" % (e["seq"], prev["seq"]))
                    fail = True
                cur, prev = st, e
            for a, b in zip(PATH, PATH[1:]):
                e = seen.get(b)
                if e is None:
                    moves.append({"from": a, "to": b, "in_ledger": False, "in_board": False if board_rows is not None else None})
                    why.append("FAIL: move %d -> %d is not in the ledger" % (a, b))
                    fail = True
                    continue
                ib = _board_has(board_rows, ticket, e["seq"], b)
                moves.append({"from": a, "to": b, "in_ledger": True, "in_board": ib})
                if ib is False:
                    why.append("FAIL: move %d -> %d has no board order of its seq" % (a, b))
                    fail = True
                elif ib is None:
                    why.append(NC + ": move %d -> %d board order not read" % (a, b))
            for e in evs:
                if e.get("source") in HAND_SOURCES or e.get("role") in PERSON_ROLES:
                    hand.append({"ticket": ticket, "type": "ledger_event", "seq": e["seq"], "source": e.get("source"), "role": e.get("role")})
    pm = list(hand)
    if messages is None:
        if not m_bad:
            why.append(NC + ": person messages were not read")
    else:
        for_me, undecided = _split_messages(messages, ticket)
        pm += [dict(m, type=m.get("type", "message")) for m in for_me]
        if undecided:
            why.append(NC + ": %d person message(s) have a ticket that cannot be decided" % undecided)
    if pm:
        fail = True
        why.append("FAIL: %d person message or hand move touched the ticket" % len(pm))
    # failures and the notifier
    if evs is None:
        fn = NC
    else:
        fails = [e for e in evs if e.get("result") == FAIL_RESULT]
        odd = [e for e in evs if "result" not in e or (e["result"] is not None and not (isinstance(e["result"], str) and e["result"] in KNOWN_RESULTS))]
        odd += [e for e in evs if e.get("result") == "not checked"]
        if odd:
            why.append(NC + ": %d ledger event(s) have a result that is missing, not a known word or not checked" % len(odd))
        if not fails:
            fn = "no failure"
        elif notifier_events is None:
            fn = NC
            if not n_bad:
                why.append(NC + ": notifier events were not read")
        else:
            sent = [r for r in _mine(notifier_events, ticket) if r.get("kind") == "NOTIFY" and r.get("status") == "sent" and _lead_ok(_payload(r).get("lead"))]
            if not sent:
                fn = "no"
                fail = True
                why.append("FAIL: a failure event has no sent notifier event to the lead")
            elif len(sent) > len(fails):
                fn = "no"
                fail = True
                why.append("FAIL: the lead was told %d times for %d failure(s)" % (len(sent), len(fails)))
            else:
                fn = "yes"
    if fail:
        verdict = "FAIL"
    elif why:
        verdict = NC
    else:
        verdict = "PASS"
    return {"ticket": ticket, "read_at": read_at, "moves": moves, "person_messages": pm, "failure_notified": fn, "verdict": verdict, "why": why}
