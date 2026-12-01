"""V3 acceptance, piece (a): the judge of one ticket's run Backlog -> Released. PURE: no I/O, no clock (read_at is passed in and only echoed back).
check(ticket, ledger_events, board_rows, notifier_events, messages, read_at=None) -> {ticket, read_at, moves, person_messages, failure_notified, verdict, why}.
Shapes are the real ones (all JSON-decoded dicts):
 ledger_events  = event_log rows (ledger.py:119-123): ticket, seq, kind, stage (engine number 0..6), source, role, result. 4R is stage 4 (ledger.stage_of, ledger.py:26).
 board_rows     = outbox rows of kind BOARD_SET (board_queue.py:22): ticket, kind, payload {field: 'status', value: <board text>}, idem_key 'BOARD_SET:<ticket>:status:seq<N>'. The move is on the board when the row of that seq carries board_queue.status_text(stage).
 notifier_events= outbox rows of kind NOTIFY (notifier.py, notify()): ticket, kind, payload {lead, reason, deadline}, status 'sent'|'pending'.
 messages       = person messages about tickets: [{ticket, ...}]. NO shape exists in the engine for them; this module only reads the ticket field.
A fact that is None was not read: that item is NOT CHECKED and the verdict is never PASS. A fact that was read and is wrong gives FAIL."""
import json

from . import board_queue

NC = "NOT CHECKED"
PATH = (0, 1, 2, 3, 4, 5, 6)
HAND_SOURCES = ("back-move", "forward-move")      # back_move.py SOURCE / FWD_SOURCE (the sources of a move made by hand)
PERSON_ROLES = ("Alan", "Jarvis", "Wanda")        # roles.py LEDGER_ROLES: the three that are people
FAIL_RESULT = "fail"                              # ledger.py RESULTS


def _payload(row):
    p = row.get("payload")
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except ValueError:
            return {}
    return p if isinstance(p, dict) else {}


def _blank(x):
    return x is None or not str(x).strip()


def _mine(rows, ticket):
    return [r for r in rows if isinstance(r, dict) and str(r.get("ticket")) == ticket]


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
    ticket = str(ticket)
    why, fail = [], False
    moves, hand = [], []
    if ledger_events is None:
        why.append(NC + ": ledger events were not read")
        evs = None
    else:
        evs = sorted(_mine(ledger_events, ticket), key=lambda e: e["seq"] if isinstance(e.get("seq"), int) and not isinstance(e.get("seq"), bool) else 10 ** 12)
        if any(not isinstance(e.get("seq"), int) or isinstance(e.get("seq"), bool) for e in evs):
            why.append(NC + ": a ledger event of the ticket has no whole seq")
            evs = None
    if board_rows is None:
        why.append(NC + ": board rows were not read")
    if evs is not None:
        if not evs:
            why.append("FAIL: no ledger event for the ticket")
            fail = True
        else:
            if evs[0].get("stage") != 0:
                why.append("FAIL: the first ledger event is at stage %r, not 0 (Backlog)" % (evs[0].get("stage"),))
                fail = True
            seen, cur = {}, None      # stage -> the first event that entered it from the stage before
            for e in evs:
                st = e.get("stage")
                if not isinstance(st, int) or isinstance(st, bool):
                    continue
                if cur is not None and st != cur:
                    if st == cur + 1 and st not in seen:
                        seen[st] = e
                    else:
                        extra = {"from": cur, "to": st, "in_ledger": True, "in_board": _board_has(board_rows, ticket, e["seq"], st)}
                        moves.append(extra)
                        why.append("FAIL: a move %d -> %d is not the next stage" % (cur, st))
                        fail = True
                cur = st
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
        why.append(NC + ": person messages were not read")
    else:
        pm += [dict(m, type=m.get("type", "message")) for m in _mine(messages, ticket)]
    if pm:
        fail = True
        why.append("FAIL: %d person message or hand move touched the ticket" % len(pm))
    # failures and the notifier
    if evs is None:
        fn = NC
    else:
        fails = [e for e in evs if e.get("result") == FAIL_RESULT]
        if not fails:
            fn = "no failure"
        elif notifier_events is None:
            fn = NC
            why.append(NC + ": notifier events were not read")
        else:
            sent = [r for r in _mine(notifier_events, ticket) if r.get("kind") == "NOTIFY" and r.get("status") == "sent" and not _blank(_payload(r).get("lead"))]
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
