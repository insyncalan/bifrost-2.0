#!/usr/bin/env python3
"""board_tick: the board Status follows the ledger (row board tick, row 2255: forward, back, clear). Reads the KV rows (read only) and the board items file; one Dum-E project.field.set order per card whose Status is BEHIND the ledger (forward), one per card AHEAD of it (back, to the ledger Status), and one per board card with a Status but no KV row (clear: payload clear=true; only with a good KV read and one card); an unknown text or a missing card is NOT CHECKED and no card is created. A clear the verb does not take is NOT CHECKED per card and no further clear is called.
Dry by default (0 Dum-E calls). --team-outbox FILE --team-field ID (with --send) also sends the Team orders queued in the outbox file of builder_assign_tick; the option ids come from the options file "team" map. --send --status-field ID [--options FILE] [--board-json FILE] sends through board_apply.live_client; --max-orders N (default 20) caps one run, the rest are deferred. --print-cron prints the cron line (never with --send) and installs nothing.
Exit 0 = ran clean (or the lock was held), 1 = REFUSED before anything ran, 2 = anything NOT CHECKED. Never writes the KV, never opens sqlite. LIMIT: live option names, field id, Dum-E allow rule and the tower board_sync are NOT CHECKED."""
import argparse
import datetime
import fcntl
import os
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import board_tick, kv_ledger, notifier  # noqa: E402
import board_apply  # noqa: E402
import shadow_daily  # noqa: E402

NAME = "board-tick"
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
FUTURE_SLACK_S = 300      # row 2183: a file more than this ahead of now is from the future, not fresh
SQLITE_MAGIC = b"SQLite format 3\x00"
CRON_MINUTE = 11      # not 2-57/5 (merge tick, every 5 minutes) and not a feed minute (3,8,13,...)


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def cron_lines(a):
    lock = os.path.join(a.state_dir, "board-tick.cron.lock")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "board_tick.py")
    cmd = "%s %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.state_dir))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)),
            "%d * * * * flock -n %s timeout -k 10 600 %s >> %s 2>&1 || echo \"NOT CHECKED: board-tick did not run or did not finish (lock held, timeout or error)\" >> %s" % (CRON_MINUTE, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs_dir(a), "board-tick.out")), shlex.quote(os.path.join(logs_dir(a), "board-tick.out")))]


def main(argv=None, opener=None, client=None, out=print, now=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--board-json", help="default STATE/items.json")
    ap.add_argument("--options", help="default STATE/board-options.json: {\"status\": {text: option id}}")
    ap.add_argument("--status-field", type=int)
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--clear", action="store_true", help="with --send: also send the clear orders (default OFF, never in the cron line: the live clear verb is NOT CHECKED); without it a clear is listed as 'would clear' and never sent")
    ap.add_argument("--team-outbox", help="the outbox FILE of builder_assign_tick --outbox: its queued Team orders are sent with --send (dry: counted only)")
    ap.add_argument("--team-field", type=int, help="the board Team field id; the option ids come from the options file {\"team\": {builder: option id}}")
    ap.add_argument("--max-orders", type=int, default=20)
    ap.add_argument("--max-board-age-min", type=int, default=90)
    ap.add_argument("--db", help="refused: this tool has no sqlite mode")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.max_board_age_min < 1 or a.max_orders < 1:
        out("REFUSED: --max-board-age-min and --max-orders must be 1 or more")
        return 1
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    r = kv_ledger.refuse_cli(True, a.db)
    if r is not None:
        return r
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    lock = open(os.path.join(sd, "board-tick.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("board-tick busy: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, opener, client, out, now)
    finally:
        lock.close()


def duplicate_cards(items):
    """{ticket} with more than one Issue card of the plan repo on the items list (the board dict keeps one: such a ticket gets no order)."""
    return shadow_daily.duplicate_cards(items)


def _end(out, now, send, rep, sent, deferred, nc, rc):
    ts = (now or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
    out("board-tick %s orders=%d sent=%d same=%d ahead=%d not_checked=%d deferred=%d exit=%d" % (ts, len(rep["orders"]) if rep else 0, sent, rep["same"] if rep else 0, rep["ahead"] if rep else 0, nc, deferred, rc))
    return rc


def outbox_problem(path, send):
    """Row 2183: -> None when the team outbox file may be opened, else why not, checked BEFORE any order and without touching the file. A file that is there must be a sqlite file (a 0-byte file only with --send, where the outbox is made in it); a missing file is the caller's line."""
    try:
        with open(path, "rb") as f:
            head = f.read(len(SQLITE_MAGIC))
    except OSError as e:
        return "team outbox file %s is not readable (%s)" % (path, type(e).__name__)
    if head == b"" and send:
        return None
    if head != SQLITE_MAGIC:
        return "team outbox file %s is not a sqlite file" % path
    return None


def _team(a, items, options, client, out, now):
    """The queued Team orders: sent with --send, counted otherwise. A dry run opens the file read only and changes nothing. -> NOT CHECKED lines."""
    if not os.path.isfile(a.team_outbox):
        return ["NOT CHECKED: team outbox file %s is missing (no team order planned or sent)" % a.team_outbox]
    bad = outbox_problem(a.team_outbox, a.send)
    if bad:
        return ["NOT CHECKED: %s (no team order planned or sent)" % bad]
    try:
        con = notifier.open_outbox(a.team_outbox) if a.send else notifier.open_outbox_readonly(a.team_outbox)
    except notifier.outbox_errors() as e:      # sqlite3.Error and kin, OSError: a file that cannot be opened is NOT CHECKED (any other error is a bug and is raised)
        return ["NOT CHECKED: team outbox file %s cannot be opened (%s)" % (a.team_outbox, type(e).__name__)]
    try:
        ts = int((now or datetime.datetime.now(DUBAI)).timestamp())
        res = board_tick.send_team_orders(con, ts, client or board_apply.live_client, board_apply.item_ids(items), a.team_field, options, dry=not a.send)
    except notifier.outbox_errors() as e:      # a missing outbox table or a damaged file (sqlite3.Error); any other error is raised, not hidden
        return ["NOT CHECKED: team outbox file %s cannot be read (%s: no outbox table?)" % (a.team_outbox, type(e).__name__)]
    finally:
        con.close()
    out("team orders %s sent=%d pending=%d" % ("send" if a.send else "dry-run", res["sent"], res["pending"]))
    return res["failed"]


def _run(a, opener, client, out, now):
    sd = a.state_dir
    board_p = a.board_json or os.path.join(sd, "items.json")
    opt_p = a.options or os.path.join(sd, "board-options.json")
    options = None
    if a.send:
        options = shadow_daily.load_json(opt_p) if os.path.isfile(opt_p) else None
        if a.status_field is None or not isinstance(options, dict) or not options:
            out("REFUSED: send needs --status-field and a readable, non-empty options file %s (nothing sent, NOT CHECKED)" % opt_p)
            return _end(out, now, True, None, 0, 0, 1, 2)
    items = shadow_daily.load_json(board_p) if os.path.isfile(board_p) else None
    board = shadow_daily.board_from_items(items)
    if board is None:
        out("NOT CHECKED: board items file %s is missing or not readable (nothing planned, nothing sent)" % board_p)
        return _end(out, now, a.send, None, 0, 0, 1, 2)
    if a.send:
        raw = (now or datetime.datetime.now(DUBAI)).timestamp() - os.path.getmtime(board_p)
        age = max(0, int(raw // 60))
        if raw < -FUTURE_SLACK_S:      # row 2183: a file from the future is not fresh
            out("NOT CHECKED: board items file is in the future (%d min ahead of now): nothing sent" % (-raw // 60))
            return _end(out, now, True, None, 0, 0, 1, 2)
        if age > a.max_board_age_min:
            out("NOT CHECKED: board items file is %d min old (max %d): nothing sent" % (age, a.max_board_age_min))
            return _end(out, now, True, None, 0, 0, 1, 2)
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return _end(out, now, a.send, None, 0, 0, 1, 2)
    try:
        rows = kvl.rows()
        failed = dict(getattr(kvl, "failed", None) or {})
    except kv_ledger.NotChecked as e:
        out(str(e))
        kvl.close()
        return _end(out, now, a.send, None, 0, 0, 1, 2)
    def revision(t):      # read only: get(ticket) of the opened KV gives (row, revision)
        got = kvl.get(t)
        return got[1] if got else None
    try:
        rep = board_tick.plan(rows, board, board_apply.item_ids(items), skip=set(failed), revisions=revision, dups=duplicate_cards(items))
    finally:
        kvl.close()
    nc = kv_ledger.failed_lines(failed) + rep["not_checked"]
    res = {"sent": 0, "deferred": 0, "failed": [], "states": {}}
    if a.send and a.team_outbox and os.path.isfile(a.team_outbox) and outbox_problem(a.team_outbox, True):      # row 2183: a bad outbox is caught BEFORE any order
        out("NOT CHECKED: %s (no order sent)" % outbox_problem(a.team_outbox, True))
        return _end(out, now, True, rep, 0, 0, 1, 2)
    if a.send:
        held = [o for o in rep["orders"] if o["kind"] == "clear" and not a.clear]      # flag OFF: listed, never sent, never counted against the cap
        res = board_tick.send_orders([o for o in rep["orders"] if o not in held], a.status_field, options, client or board_apply.live_client, a.max_orders)
        for o in held:
            res["states"][o["ticket"]] = "held"
        nc += res["failed"]
        if res["deferred"]:      # row 2183: deferred orders are counted, they are not sent this run
            nc.append("NOT CHECKED: %d orders deferred (--max-orders %d): sent at the next run" % (res["deferred"], a.max_orders))
    else:
        res["deferred"] = max(0, len(rep["orders"]) - a.max_orders)
    if a.team_outbox:
        nc += _team(a, items, options if a.send else None, client, out, now)
    out("board tick %s orders=%d sent=%d same=%d ahead=%d not_checked=%d back=%d clear=%d" % ("send" if a.send else "dry-run", len(rep["orders"]), res["sent"], rep["same"], rep["ahead"], len(nc), rep["back"], rep["clear"]))
    for i, o in enumerate(rep["orders"]):
        st = res["states"].get(o["ticket"])
        if not a.send:
            verb = "would send" if i < a.max_orders else "deferred"
        else:
            verb = {"sent": "sent", "failed": "FAILED", "deferred": "deferred", "held": "would send", "held_probe": "would send"}[st]
        if o["kind"] == "clear":
            out("  %s ticket %s status '%s' key %s%s" % ("would clear" if verb == "would send" else verb + " clear", o["ticket"], o["frm"], o["key"], " (--clear is off: not sent)" if st == "held" else " (probe already sent)" if st == "held_probe" else ""))
        else:
            out("  %s ticket %s status '%s' -> '%s' key %s" % (verb, o["ticket"], o["frm"], o["to"], o["key"]))
    for ln in nc:
        out(ln)
    if not a.send:
        out("dry: nothing was sent to the board (add --send)")
    return _end(out, now, a.send, rep, res["sent"], res["deferred"], len(nc), 2 if nc else 0)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run_exit1_ok("board_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
