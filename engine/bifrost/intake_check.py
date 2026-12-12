"""Intake integrity check, read-only, for every reconcile. Flags per ticket:
  (a) a READY_CHECK_PASSED event with no body_hash (the ledger itself);
  (b) the five-item hash of the LIVE issue body differs from the ledger's last ready hash (the last READY_CHECK_PASSED with a hash); at stage 2+ this is only reported, no event is made;
  (c) the ledger stage differs from the board Status, or the issue is closed while the ledger says stage 0 to 4.
  python3 -m bifrost.intake_check --db ledger.sqlite [--bodies FILE] [--board-json FILE] [--json]      (from engine/)
--db is opened mode=ro; --bodies = {ticket: live issue body}; --board-json = {"tickets": {t: {"project_fields": {"Status": {"raw": "2 Build"}}, "issue_state": "open"}}}. No network, no gh, nothing is written.
A missing input or a ticket missing from it is listed as 'not checked: reason', never as clean. Board Status -> ledger stage comes from the stage list of rules/transitions.json plus the old names seed_stage knows; '3 PR open' (draft or not decides) and unknown names are not compared.
--kv (stage reads from the KV ledger, kv_ledger.KVLedger; run_kv(kvl, ...) is the function the tests call): the CLI opens the live KV (kv_ledger.open_live; NOT CHECKED, exit 2, when it cannot be reached). In KV mode (a) and (b) read event bodies, which the KV does not hold: each ticket says NOT CHECKED, never a pass. A provisional stage is named so.
Exit 0 = no flag, 1 = at least one flag, 2 = bad usage or the db/an input file cannot be read. Standard library only."""
import argparse
import json
import os
import sqlite3
import sys

from . import regfile, kv_ledger, kv_pickup_plan as kv_plan, ready, seed_stage

STAGE_NAMES = {"0 Backlog": 0, "1 Ready for Build": 1, "2 Build": 2, "3 QA": 3, "4 Ready to Merge": 4, "4 Rework": 4, "5 Merged": 5, "6 Released": 6,      # rules/transitions.json "states"
               "0 Ticket review": 0, **{n: 1 for n in seed_stage.READY_NAMES}, **seed_stage.DIRECT}      # the old board names of seed_stage, read on purpose: an item may still carry one (6 Merge ready -> 4, 7 Merged -> 5, 8 Released -> 6)


def board_stage(raw):
    """-> the ledger stage a board Status stands for, or None (not comparable)."""
    return STAGE_NAMES.get(raw) if isinstance(raw, str) else None


def _hash_of(body):
    try:
        h = json.loads(body).get("body_hash")
    except (ValueError, AttributeError):
        return None
    return h if isinstance(h, str) and h.strip() else None


def check(con, bodies=None, board=None):
    """-> (flags, not_checked). con is read only."""
    flags, nc = [], []
    if bodies is None:
        nc.append("not checked: no --bodies file, so (b) the live five-item hash is not compared")
    if board is None:
        nc.append("not checked: no --board-json file, so (c) the stage is not compared with the board")
    tickets = [r[0] for r in con.execute("SELECT DISTINCT ticket FROM event_log WHERE kind = 'READY_CHECK_PASSED' OR ticket IN (SELECT ticket FROM ticket_state) ORDER BY ticket")]
    for t in tickets:
        r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
        stage = r[0] if r else None
        hashes = [(eid, _hash_of(b)) for eid, b in con.execute("SELECT event_id, body FROM event_log WHERE ticket = ? AND kind = 'READY_CHECK_PASSED' ORDER BY seq", (t,))]
        for eid, h in hashes:
            if h is None:
                flags.append({"ticket": t, "flag": "a", "stage": stage, "event_id": eid, "why": "READY_CHECK_PASSED has no body_hash"})
        last = next((h for _, h in reversed(hashes) if h), None)
        if bodies is not None and last is not None:
            body = bodies.get(t)
            if not isinstance(body, str):
                nc.append("not checked: %s has no live body in --bodies (b)" % t)
            else:
                live = ready.five_items_hash(body)
                if live != last:
                    flags.append({"ticket": t, "flag": "b", "stage": stage, "ledger_ready_hash": last, "live_hash": live,
                                  "why": "the live five-item hash differs from the last ready hash" + (" (live body has no five-item section)" if live is None else "") + ("; stage 2+: reported only" if stage and stage >= 2 else "")})
        if board is not None:
            item = (board.get("tickets") or {}).get(t) if isinstance(board, dict) else None
            if not isinstance(item, dict):
                nc.append("not checked: %s is not in --board-json (c)" % t)
                continue
            raw = ((item.get("project_fields") or {}).get("Status") or {}).get("raw")
            bs = board_stage(raw)
            if bs is None:
                nc.append("not checked: %s board Status %r has no single ledger stage (c)" % (t, raw))
            elif stage is not None and bs != stage:
                flags.append({"ticket": t, "flag": "c", "ledger_stage": stage, "board_stage": bs, "board_status": raw, "why": "ledger stage %s, board Status %r (stage %s)" % (stage, raw, bs)})
            if str(item.get("issue_state", "")).lower() == "closed" and stage is not None and stage <= 4:
                flags.append({"ticket": t, "flag": "c", "ledger_stage": stage, "issue_state": "closed", "why": "the issue is closed, the ledger says stage %s" % stage})
    return flags, nc


KV_NC = "NOT CHECKED: the KV holds no event bodies"


def run_kv(kvl, bodies=None, board=None, tickets=None):
    """The one read is kvl.rows(); the decision is kv_decide."""
    rows = kvl.rows()
    flags, nc, stages = kv_decide(rows, bodies, board, tickets)
    f = getattr(kvl, "failed_lines", None)
    return flags, nc + (list(f()) if callable(f) else []), stages


def kv_decide(rows, bodies=None, board=None, tickets=None):
    """PURE: rows = {ticket: KV row dict}. Same flags as check() with the stage by name from the rows. -> (flags, not_checked, {ticket: (engine stage, provisional)}). (a)/(b) need event bodies: not checked for every ticket."""
    flags, nc, stages = [], [], {}
    if bodies is None:
        nc.append("not checked: no --bodies file, so (b) the live five-item hash is not compared")
    if board is None:
        nc.append("not checked: no --board-json file, so (c) the stage is not compared with the board")
    for t in (sorted(rows, key=int) if tickets is None else [str(x) for x in tickets]):
        stage, prov, why = kv_plan.row_stage(rows.get(t))
        if stage is None:
            nc.append("not checked: %s has no row in the KV" % t if rows.get(t) is None else "not checked: %s %s" % (t, why[len("not checked: "):]))
            continue
        stages[t] = (stage, prov)
        pv = " (provisional)" if prov else ""
        nc.append("not checked: %s stage %s%s (a)(b): %s" % (t, stage, pv, KV_NC))
        if board is None:
            continue
        item = (board.get("tickets") or {}).get(t) if isinstance(board, dict) else None
        if not isinstance(item, dict):
            nc.append("not checked: %s is not in --board-json (c)" % t)
            continue
        raw = ((item.get("project_fields") or {}).get("Status") or {}).get("raw")
        bs = board_stage(raw)
        if bs is None:
            nc.append("not checked: %s board Status %r has no single ledger stage (c)" % (t, raw))
        elif bs != stage:
            if prov:
                nc.append("not checked: %s stage %s is provisional, board Status %r (stage %s) (c)" % (t, stage, raw, bs))
            else:
                flags.append({"ticket": t, "flag": "c", "ledger_stage": stage, "board_stage": bs, "board_status": raw, "why": "ledger stage %s, board Status %r (stage %s)" % (stage, raw, bs)})
        if str(item.get("issue_state", "")).lower() == "closed" and stage <= 4:
            flags.append({"ticket": t, "flag": "c", "ledger_stage": stage, "issue_state": "closed", "why": "the issue is closed, the ledger says stage %s%s" % (stage, pv)})
    return flags, nc, stages


def kv_clean(flags, nc):
    """Like clean(): False = a flag, None = something not checked (always, with event bodies missing), True only with neither."""
    return False if flags else (None if nc else True)


def gather(con, ticket, bodies=None, board=None):
    """The sweep gather "intake_check" (plan R1, stages 0 and 1): this one ticket's flags and not-checked facts, same rules as check(). -> {"flags": [...], "not_checked": [...]} or None (the ticket is not in the ledger: not read)."""
    t = str(ticket)
    try:
        if con.execute("SELECT 1 FROM ticket_state WHERE ticket = ?", (t,)).fetchone() is None and con.execute("SELECT 1 FROM event_log WHERE ticket = ? LIMIT 1", (t,)).fetchone() is None:
            return None
        flags, nc = check(con, bodies, board)
    except sqlite3.OperationalError as e:
        if "no such table: ticket_state" in str(e):      # a ledger without the table: not read (None), never a raise
            return None
        raise
    mine = [x for x in nc if " no --" in x[:30] or (" %s " % t) in x]
    return {"flags": [f for f in flags if f["ticket"] == t], "not_checked": mine}


def clean(data):
    """The sweep verify "intake_clean": True = read and no flag, False = a flag, None = not read or something not checked (never a pass)."""
    if not isinstance(data, dict):
        return None
    if data.get("flags"):
        return False
    return None if data.get("not_checked") else True


def unclean_why(data):
    """Row 2326: the words for a None from clean(): which fact was not read or checked (at most two, then a count)."""
    if not isinstance(data, dict):
        return "the intake data was not read"
    nc = [str(x).replace("not checked: ", "", 1)[:110] for x in (data.get("not_checked") or [])]
    if not nc:
        return "no flag and nothing listed as not checked"
    return "; ".join(nc[:2]) + (" (and %d more)" % (len(nc) - 2) if len(nc) > 2 else "")


def _load(path, what):
    data = json.loads(regfile.read_regular_text(path))
    if not isinstance(data, dict):
        raise ValueError("%s is not a JSON object" % what)
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="stage reads from the live KV ledger (the NATS bucket ITEMS, read only); NOT CHECKED, exit 2, when it cannot be reached")
    ap.add_argument("--bodies")
    ap.add_argument("--board-json")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        kvl = kv_ledger.cli_open("intake-check")
        if kvl is None:
            return 2
        try:
            bodies = _load(a.bodies, "--bodies") if a.bodies else None
            board = _load(a.board_json, "--board-json") if a.board_json else None
            flags, nc, stages = run_kv(kvl, bodies, board)
        except (OSError, ValueError) as e:
            print("not checked: %s" % e, file=sys.stderr)
            return 2
        finally:
            kvl.close()
        if a.json:
            print(json.dumps({"flags": flags, "not_checked": nc}, sort_keys=True))
        else:
            for f in flags:
                print("%s (%s) %s" % (f["ticket"], f["flag"], json.dumps({k: v for k, v in f.items() if k not in ("ticket", "flag")}, sort_keys=True)))
            for x in nc:
                print(x)
            print("%d flags, %d not checked" % (len(flags), len(nc)))
        return 1 if flags else (2 if nc else 0)
    if not a.db:
        print("not checked: --db is required", file=sys.stderr)
        return 2
    try:
        try:
            fd = regfile.open_fd(a.db)      # open once: a symlink, a FIFO, a folder is refused; sqlite reads this file, not the path again
        except OSError:
            raise OSError("--db %s is not a file" % a.db) from None
        try:
            bodies = _load(a.bodies, "--bodies") if a.bodies else None
            board = _load(a.board_json, "--board-json") if a.board_json else None
            con = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
            try:
                flags, nc = check(con, bodies, board)
            finally:
                con.close()
        finally:
            os.close(fd)
    except (OSError, ValueError, sqlite3.Error) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps({"flags": flags, "not_checked": nc}, sort_keys=True))
    else:
        for f in flags:
            print("%s (%s) %s" % (f["ticket"], f["flag"], json.dumps({k: v for k, v in f.items() if k not in ("ticket", "flag")}, sort_keys=True)))
        for x in nc:
            print(x)
        print("%d flags, %d not checked" % (len(flags), len(nc)))
    return 1 if flags else 0


if __name__ == "__main__":
    sys.exit(main())
