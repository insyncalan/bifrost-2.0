#!/usr/bin/env python3
"""v3_acceptance_run (row 2206, G11, V3): the reader that feeds engine/bifrost/v3_acceptance.check for ONE ticket, so the done-check of row 2027 has a command. READ ONLY.

    python3 tools/v3_acceptance_run.py TICKET --items FILE --board-orders FILE --notifier FILE --messages FILE

Sources (nothing is written, no ledger move, no tick, no GitHub call, no Dum-E call):
  the KV row           kv_ledger.cli_open("v3-acceptance-run").rows(), only to say the ticket has a row and which stage numbering it is read by; the KV holds NO event log.
  the stage events     the stream ENGINE_EVENTS through stage_events.read_events(stage_events_store.open_reader()), the events of this ticket; each becomes {ticket, seq = source_rev, stage = engine stage, source = actor, role} (numbering as tools/sweep_events.py: events before a stage-renumber event by the old numbers, the rest by the row's).
  --items              the stored Dum-E project items as the store doc {fetched_at, body} (what `dume_store.py get project.items.3` prints; the body is the items list as json text): the card of the ticket gives the board Status and Release (AP3).
  --board-orders       an export object {"written_at": int epoch seconds, "rows": [...]}; rows = the BOARD_SET outbox rows ({ticket, kind, payload, idem_key}) the judge matches to each move.
  --notifier           an export object {"written_at": int epoch seconds, "rows": [...]}; rows = the NOTIFY outbox rows (the tower's NOTIFY outbox rows, exported).
  --messages           an export object {"written_at": int epoch seconds, "rows": [...]}; rows = the person messages about tickets ([{ticket, ...}]).
  The written_at is the exporter's own clock, inside the json (row 2232). A file with no written_at, a written_at that is not an int (a string, a float, a bool, null, a negative), one older than 2 hours or more than 5 minutes ahead of now, or a file that is not that object, is NOT CHECKED, never a PASS. A bare json list (the old form) is NOT CHECKED until the exporter writes the object.
Every file must be a regular file (lstat, O_NONBLOCK|O_NOFOLLOW, fstat: a FIFO cannot hang the run), at most 8 MiB, valid UTF-8 json without NaN, nested at most 100 deep. Wrong types, an unreadable input, a ticket with no KV row or no card are NOT CHECKED, never a pass. The ticket is ASCII digits.
Output: a first line naming the ticket, one line per AP (AP1 the six moves, AP2 no person message or hand move, AP3 board Status Released and Release set; "closed" is not judged), one NOTIFY line (failures told to a lead), one verdict line.
Exit 0 = every AP passes, 1 = an AP fails, 2 = anything NOT CHECKED or a bad argument.
Result: the stage event's own "result" field goes to the judge as it is. Absent or null = no result recorded (ledger.py allows it; the stream's stage events do not store one today, so the NOTIFY check sees a failure only when an event carries "fail"). Anything else than "pass" or "fail" (also "not checked") is NOT CHECKED, rc 2.
Age: --items must be at most 6 hours old by the fetched_at inside the store doc; a fetched_at that is missing, not a finite number, a bool, in the future or older is "NOT CHECKED", rc 2. The file time (mtime) is never read.
Export age: the board orders, notifier and messages files are at most 2 hours old by the written_at inside; the file time (mtime) is never read, so a stale EMPTY export cannot give an AP2 PASS.
LIMIT: the caller must still give a current export of the person messages: written_at is what the exporter says, it is not proof that the export was complete.
NOTIFY: a stage event with no result recorded cannot show a failure, so NOTIFY is NOT CHECKED (declared limit), never PASS, unless every event of the ticket carries a result.
LIMIT: the stored files for the board orders, the notifier events and the messages are NOT wired here: the caller gives them. The BOARD_SET key carries the ledger seq; this tool uses the KV revision (source_rev) as seq: that they are the same number is NOT CHECKED.
LIMIT: not run against the live KV or the live stream. A pass here is evidence, not the done-check of row 2027."""
import argparse
import json
import os
import re
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import board_queue, kv_ledger, stage_events, stage_events_store, v3_acceptance  # noqa: E402
import shadow_daily  # noqa: E402

MAX_INPUT = 8 * 1024 * 1024
MAX_DEPTH = 100
RENUMBER_ACTOR = "stage-renumber"
NC = "NOT CHECKED"
EXPORT_MAX_AGE = 2 * 3600       # --board-orders, --notifier, --messages: the written_at inside must be at most this old (row 2232)
EXPORT_SKEW = 300       # a written_at at most this many seconds ahead of now is clock skew, read; more is in the future
MAX_AGE = 6 * 3600      # --items: a board file older than this is not fresh (no neighbouring tool has an age limit: the default is 6 hours)
RESULTS = ("pass", "fail")      # a stage event result the judge can read; absent or null = no result recorded


class NotChecked(Exception):
    pass


def safe_line(x):
    """one printable line: a lone surrogate or a control character is escaped, never raised on"""
    x = str(x).encode("utf-8", "backslashreplace").decode("utf-8")
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: "\\x%02x" % ord(m.group()), x)


def open_regular(path):
    """lstat, then open without blocking and never through a symlink, then fstat: only a regular file is opened. Raises OSError."""
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise OSError("not a regular file")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _no_constant(name):
    raise ValueError("not a number: %s" % name)


def too_deep(v):
    """True when the parsed json nests deeper than MAX_DEPTH (iterative)"""
    stack = [(v, 1)]
    while stack:
        x, d = stack.pop()
        if isinstance(x, (list, dict)):
            if d > MAX_DEPTH:
                return True
            stack.extend((y, d + 1) for y in (x.values() if isinstance(x, dict) else x))
    return False


def load(label, path):
    """-> the json of a regular file. The file time (mtime) is never read: it says nothing about the age of the content. Raises NotChecked(line)."""
    if not path:
        raise NotChecked("%s: %s: no file given" % (NC, label))
    try:
        fd = open_regular(path)
        try:
            data = b""
            while len(data) <= MAX_INPUT:
                chunk = os.read(fd, 1 << 20)
                if not chunk:
                    break
                data += chunk
        finally:
            os.close(fd)
    except OSError:
        raise NotChecked("%s: %s: the file could not be read" % (NC, label)) from None
    if len(data) > MAX_INPUT:
        raise NotChecked("%s: %s: the file is over %d bytes" % (NC, label, MAX_INPUT))
    try:
        v = json.loads(data.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise NotChecked("%s: %s: the file is not json (or is nested too deep)" % (NC, label)) from None
    if too_deep(v):
        raise NotChecked("%s: %s: the json is nested too deep" % (NC, label))
    return v


def export_rows(label, flag, path, now=None):
    """-> the rows list of an export file {"written_at": int epoch seconds, "rows": [...]}. The age is now - written_at (the time INSIDE the json, never the file mtime); missing, not an int (a bool, float, string, null, negative), in the future by more than EXPORT_SKEW or older than EXPORT_MAX_AGE is NOT CHECKED. Raises NotChecked."""
    doc = load(label, path)
    nc = "%s: %s (%s): " % (NC, label, flag)
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
        raise NotChecked(nc + 'not an export object {"written_at", "rows": [...]}')
    w = doc.get("written_at")
    if isinstance(w, bool) or not isinstance(w, int) or w < 0:
        raise NotChecked(nc + "written_at is missing or not an int epoch second (never the file time): the age is unknown")
    age = (time.time() if now is None else now) - w
    if age < -EXPORT_SKEW:
        raise NotChecked(nc + "written_at is in the future")
    if age > EXPORT_MAX_AGE:
        raise NotChecked(nc + "written_at is %d minutes old, over the %d minute limit" % (age // 60, EXPORT_MAX_AGE // 60))
    return doc["rows"]


def engine_stage(to, numbering):
    """PURE. The engine stage of a KV stage number under a numbering (1 old 0..8, 2 new 0..6), or None outside the map."""
    if not isinstance(to, int) or isinstance(to, bool):
        return None
    if numbering == 2:
        return to if 0 <= to <= kv_ledger.NEW_MAX else None
    if 0 <= to <= kv_ledger.OLD_MAX:
        return {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}[to]
    return None


def ledger_events(ticket, events, row):
    """PURE. The stream events of one ticket (oldest first) as the judge's ledger events. A stage outside the map is kept as the raw number (the judge says FAIL for it). Raises NotChecked when the row's numbering is not readable."""
    mine = [e for e in events if e.get("ticket") == ticket]
    if not mine:
        raise NotChecked("%s: the stage event log has no event of the ticket (empty or stale)" % NC)
    row_n = kv_ledger.numbering_of(row)
    if row_n is None:
        raise NotChecked("%s: the row's stage numbering is not readable" % NC)
    first = next((i for i, e in enumerate(mine) if e.get("actor") == RENUMBER_ACTOR), None)
    out = []
    for i, e in enumerate(mine):
        if e.get("actor") == RENUMBER_ACTOR:
            continue
        n = 1 if first is not None and i < first else row_n
        st = engine_stage(e.get("to"), n)
        res = e.get("result")
        if res is not None and not (isinstance(res, str) and res in RESULTS):
            raise NotChecked("%s: an event has a result the judge cannot read" % NC)
        out.append({"ticket": ticket, "seq": e.get("source_rev"), "kind": "stage", "stage": e.get("to") if st is None else st, "source": e.get("actor"), "role": e.get("role"), "result": res})
    return out


def items_of(doc, now=None):
    """-> the items list from the Dum-E store doc {fetched_at, body} (what `dume_store.py get project.items.3` prints). The age is now - fetched_at: not a finite number, a bool, in the future or over MAX_AGE is NOT CHECKED. Raises NotChecked."""
    nc = "%s: board items: " % NC
    if not isinstance(doc, dict):
        raise NotChecked(nc + "not the store doc {fetched_at, body}")
    f = doc.get("fetched_at")
    if isinstance(f, bool) or not isinstance(f, (int, float)) or f != f or f in (float("inf"), float("-inf")):
        raise NotChecked(nc + "fetched_at is missing or not a number: the age is unknown")
    age = (time.time() if now is None else now) - f
    if age < 0:
        raise NotChecked(nc + "fetched_at is in the future")
    if age > MAX_AGE:
        raise NotChecked(nc + "fetched_at is %d hours old, over the %d hour limit" % (age // 3600, MAX_AGE // 3600))
    body = doc.get("body")
    if not isinstance(body, str):
        raise NotChecked(nc + "the store body is not text")
    try:
        items = json.loads(body, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        raise NotChecked(nc + "the store body is not json") from None
    if too_deep(items):
        raise NotChecked(nc + "the json is nested too deep")
    return items


def card_of(items, ticket):
    """-> {"status", "release"} of the ticket's card. Raises NotChecked."""
    board = shadow_daily.board_from_items(items)
    if board is None:
        raise NotChecked("%s: board items: not a list of readable items" % NC)
    n = 0
    for it in items:      # board_from_items keeps the LAST card of a ticket: two cards would let their order decide the verdict
        c = it.get("content") if isinstance(it.get("content"), dict) else {}
        if it.get("type") == "Issue" and c.get("repository") == shadow_daily.PLAN_REPO and str(c.get("number")) == ticket:
            n += 1
    if n > 1:
        raise NotChecked("%s: board items: two cards for the ticket (%d): not judged" % (NC, n))
    if ticket not in board:
        raise NotChecked("%s: board items: the ticket has no card" % NC)
    return board[ticket]


def aps(res, card, evs=()):
    """-> [(name, status, text)] from the judge's result and the card. status is PASS, FAIL or NOT CHECKED."""
    groups = {"AP1": [], "AP2": [], "NOTIFY": []}
    for w in res["why"]:
        g = "AP2" if "person message or hand move" in w else "NOTIFY" if ("failure event" in w or "the lead was told" in w or "notifier" in w) else "AP1"
        groups[g].append(w)
    out = []
    for name in ("AP1", "AP2", "NOTIFY"):
        ws = groups[name]
        st = "FAIL" if any(w.startswith("FAIL") for w in ws) else NC if ws else "PASS"
        txt = "; ".join(w[len(NC) + 2:] if w.startswith(NC + ": ") else w for w in ws) if ws else {"AP1": "moves 0-1, 1-2, 2-3, 3-4, 4-5, 5-6 in the ledger events and the board orders", "AP2": "0 person messages or hand moves", "NOTIFY": "failures told to a lead: %s" % res["failure_notified"]}[name]
        if name == "NOTIFY" and st == "PASS" and any(e.get("result") is None for e in evs):
            st, txt = NC, "a stage event has no result recorded, so a failure cannot be seen (declared limit)"
        out.append((name, st, txt))
    released = board_queue.status_text(6, None)
    rel = card["release"]
    if card["status"] != released:
        out.append(("AP3", "FAIL", "the board Status is %r, not %r" % (card["status"], released)))
    elif not isinstance(rel, str) or not rel.strip():
        out.append(("AP3", "FAIL", "the board Release is not set"))
    else:
        out.append(("AP3", "PASS", "board Status %r, Release %r (issue closed: not judged)" % (card["status"], rel)))
    return out


def main(argv=None, out=print, opener=None, reader=None, now=None):
    raw, out = out, (lambda x: raw(safe_line(x)))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ticket")
    ap.add_argument("--items", help="the Dum-E store doc {fetched_at, body}, at most 6 hours old by the fetched_at inside")
    for f, what in (("--board-orders", "BOARD_SET outbox rows"), ("--notifier", "NOTIFY outbox rows"), ("--messages", "person messages")):
        ap.add_argument(f, help='an export object {"written_at": int epoch seconds, "rows": [the %s]}; written_at older than 2 hours, missing, not an int or in the future is NOT CHECKED (the file time is never read); a bare json list is NOT CHECKED' % what)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if not (a.ticket.isascii() and a.ticket.isdigit() and len(a.ticket) <= 12):
        out("REFUSED: the ticket must be ASCII digits")
        return 2
    try:
        return _run(a, out, opener or kv_ledger.cli_open, reader, now)
    except Exception as e:      # noqa: BLE001  never a traceback
        out("%s: v3_acceptance_run could not finish (%s)" % (NC, type(e).__name__))
        return 2


def _run(a, out, opener, reader, now=None):
    t = a.ticket
    try:
        kv = opener("v3-acceptance-run")
    except Exception:      # noqa: BLE001
        kv = None
    if kv is None:
        out("%s: the KV could not be opened" % NC)
        return 2
    try:
        try:
            rows = kv.rows()
        except Exception as e:      # noqa: BLE001
            out("%s: the KV rows could not be read (%s)" % (NC, type(e).__name__))
            return 2
    finally:
        try:
            kv.close()
        except Exception:      # noqa: BLE001
            pass
    if not isinstance(rows, dict) or not isinstance(rows.get(t), dict):
        out("%s: the ticket %s has no readable row in the KV" % (NC, t))
        return 2
    try:
        events, why = stage_events.read_events(reader() if reader else stage_events_store.open_reader())
    except Exception as e:      # noqa: BLE001
        events, why = None, "the event log reader could not be made: %s" % type(e).__name__
    if events is None:
        out("%s: the stage event log could not be read (%s)" % (NC, why))
        return 2
    try:
        evs = ledger_events(t, events, rows[t])
        card = card_of(items_of(load("board items", a.items), now), t)
        inputs = [export_rows("board orders", "--board-orders", a.board_orders, now), export_rows("notifier events", "--notifier", a.notifier, now), export_rows("messages", "--messages", a.messages, now)]
    except NotChecked as e:
        out(str(e))
        return 2
    res = v3_acceptance.check(t, evs, inputs[0], inputs[1], inputs[2])
    out("v3_acceptance ticket %s" % t)
    lines = aps(res, card, evs)
    for name, st, txt in lines:
        out("%s %s: %s" % (name, st, txt))
    sts = [s for _, s, _ in lines]
    rc = 1 if "FAIL" in sts else 2 if NC in sts else 0
    out("v3_acceptance verdict=%s ticket=%s" % ({0: "PASS", 1: "FAIL", 2: NC}[rc], t))
    return rc


if __name__ == "__main__":
    sys.exit(main())
