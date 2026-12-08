#!/usr/bin/env python3
"""W9-4i: sends the pending BOARD_SET orders (put in the outbox by drift_daily --apply) to the board through Dum-E project.field.set. Prints ONE line: board_apply DAY sent=N failed=N pending=N not_checked=N (applied|dry-run).

    python3 tools/board_apply.py --db LEDGER --board-json ITEMS.json --status-field ID --release-field ID [--options FILE] [--apply]

Without --apply it runs on a COPY of the ledger, calls Dum-E not at all and the file is not touched. --board-json is the project items list (each item's "id" is the item id). --options is JSON {"status": {"<text>": "<option id>"}, "release": {...}}: Dum-E takes the option id as value, never the text; a text with no mapping is a failed row, pending, no call. Exit 0 = ran, 2 = NOT CHECKED (no ledger, board file unreadable, a rejected order, --apply with a missing/unreadable --options file: nothing sent).
--kv (tower python only): the plan only, from the live KV rows (bucket ITEMS) and --board-json; no --db, no --apply (NOT CHECKED: --apply is not built for --kv), no Dum-E call, nothing written. Prints "board_apply DAY kv would_set=N same=N not_on_board=N not_checked=N dry-run" and one "would set" line per card whose board Status is not the KV row's. Exit 2 when anything is NOT CHECKED.
--print-cron [--python P] [--checkout C] (row 2033): prints the one cron line (the job's `at` from heartbeat.JOBS, python, this tool; no argument, no --apply) and nothing else; it installs and writes nothing.
LIMIT: --kv has no outbox (the BOARD_SET orders live in the sqlite ledger) and no send path: the plan is the Status, the Team (the row's builder) and the Release (the row's tag, stage 6 or later) each KV row implies; Team and Release need the option ids in --options (\"team\": {builder: id}, \"release\": {tag: id}), absent = that line NOT CHECKED with its reason.
LIMIT: the field ids may be stale; none is hard-coded.
LIMIT: live Dum-E, the live board and the real field ids are NOT CHECKED; the tests use a fake client."""
import argparse
import datetime
import json
import os
import shutil
import stat
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import board_writer, db, drift, heartbeat, kv_ledger  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def live_client(op, pl, key):
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    import dume_client
    return dume_client.send(op, "plan", "0", pl, "bifrost", key, "board write from ledger outbox")


def item_ids(items):
    out = {}
    for it in items if isinstance(items, list) else []:
        c = it.get("content") if isinstance(it, dict) and isinstance(it.get("content"), dict) else {}
        if it.get("type") == "Issue" and c.get("repository") == shadow_daily.PLAN_REPO and it.get("id") and isinstance(c.get("number"), int):
            out[str(c["number"])] = it["id"]
    return out


KV_RELEASE_NOTE = "NOT CHECKED: --kv plans the Status field only; the release field is not planned"
MAX_OPTIONS_BYTES = 1048576      # a --options file larger than 1 MiB is hostile input: NOT CHECKED, never read whole
MAX_TEXT = 100      # a Team or builder text longer than this is hostile input: NOT CHECKED, never echoed whole


def _no_dup_keys(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate key %s" % _short(k))
        d[k] = v
    return d


def load_options_kv(path):
    """(options dict, None) or (None, the cause). The --options file for --kv: a regular file (no symlink, FIFO, directory), at most MAX_OPTIONS_BYTES, a JSON object with no duplicate key at any depth. Never raises."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return None, "it is not a regular file"
        if st.st_size > MAX_OPTIONS_BYTES:
            return None, "it is larger than %d bytes" % MAX_OPTIONS_BYTES
        with shadow_daily._open_regular(path) as f:
            raw = f.read(MAX_OPTIONS_BYTES + 1)
        if len(raw) > MAX_OPTIONS_BYTES:
            return None, "it is larger than %d bytes" % MAX_OPTIONS_BYTES
        data = json.loads(raw, object_pairs_hook=_no_dup_keys)
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        return None, ("it has a duplicate key" if "duplicate key" in str(e) else "it is missing or not readable JSON")
    if not isinstance(data, dict):
        return None, "it is not a JSON object"
    return data, None


def item_teams(items):
    """{ticket: the card's Team value as the items file holds it}; no Team key = no entry."""
    out = {}
    for it in items if isinstance(items, list) else []:
        c = it.get("content") if isinstance(it, dict) and isinstance(it.get("content"), dict) else {}
        if it.get("type") == "Issue" and c.get("repository") == shadow_daily.PLAN_REPO and isinstance(c.get("number"), int) and "team" in it:
            out[str(c["number"])] = it["team"]
    return out


def _short(v):
    s = repr(v)
    return s if len(s) <= 40 else s[:37] + "..."


def kv_extra(t, r, st, b, item, options, teams, out):
    """Team and Release orders of one row (options = the --options dict; teams = {ticket: board Team}). Appends to out; never raises."""
    ids_ = options if isinstance(options, dict) else {}
    builder = kv_ledger.field_of(r, "builder")
    if builder is None:
        out["not_checked"].append("NOT CHECKED: ticket %s: the row has no builder, so no Team order is planned" % t)
    else:
        if not isinstance(builder, str) or not builder or len(builder) > MAX_TEXT:
            out["not_checked"].append("NOT CHECKED: ticket %s: the builder %s is not a usable name (no Team order)" % (t, _short(builder)))
        elif not isinstance(ids_.get("team"), dict):
            out["not_checked"].append("NOT CHECKED: ticket %s: the options have no \"team\" key, so the Team option id of builder %s is not known (no order)" % (t, _short(builder)))
        elif not isinstance(ids_["team"].get(builder), str) or not ids_["team"][builder] or len(ids_["team"][builder]) > MAX_TEXT:
            out["not_checked"].append("NOT CHECKED: ticket %s: builder %s has no Team option id (no order)" % (t, _short(builder)))
        else:
            cur = (teams or {}).get(t)
            if cur is not None and (not isinstance(cur, str) or len(cur) > MAX_TEXT):
                out["not_checked"].append("NOT CHECKED: ticket %s: the board Team value is not usable text (no order)" % t)
            elif cur != builder and item:
                out["orders"].append({"ticket": t, "field": "team", "frm": cur, "to": builder, "item": item, "option": ids_["team"][builder]})
    if st >= 6:
        tag = r.get("release") if isinstance(r, dict) else None
        if not isinstance(tag, str) or not tag or len(tag) > MAX_TEXT:
            out["not_checked"].append("NOT CHECKED: ticket %s: at stage %d with no release tag on the row (%s; no Release order)" % (t, st, "none" if tag is None else _short(tag)))
        elif b.get("release") == tag:
            pass
        elif not isinstance(ids_.get("release"), dict) or not isinstance(ids_["release"].get(tag), str) or not ids_["release"][tag] or len(ids_["release"][tag]) > MAX_TEXT:
            out["not_checked"].append("NOT CHECKED: ticket %s: release tag %s has no Release option id (no order)" % (t, _short(tag)))
        elif item:
            out["orders"].append({"ticket": t, "field": "release", "frm": b.get("release"), "to": tag, "item": item, "option": ids_["release"][tag]})


def kv_plan(rows, board, item_by_ticket, options=None, teams=None):
    """PURE. The Status orders that would bring the board to the KV rows; with options (a dict, the --options file: "team" {builder: option id}, "release" {tag: option id}) also the Team order (the row's builder, kv_ledger.field_of(row, "builder") as KVLedger.builder reads it) and, at engine stage 6 or later, the Release order (the row's release tag). options=None plans the Status only, as before. rows = {ticket: KV row dict}, board = {ticket: {"status", ...}} (shadow_daily.board_from_items), item_by_ticket = {ticket: project item id} (item_ids), teams = {ticket: board Team} (item_teams).
    -> {"orders": [{ticket, field, frm, to, item[, option]}], "same": n, "not_on_board": [tickets], "not_checked": [text]}. Never raises, writes nothing. A ticket that is not a digit string, a row outside the stage rules, a card with no status text or no item id, a ticket not on the board, a builder or tag with no option id: NOT CHECKED, no order. Board-only cards get no order."""
    out = {"orders": [], "same": 0, "not_on_board": [], "not_checked": []}
    for t, r in sorted(rows.items(), key=lambda kv: (len(str(kv[0])), str(kv[0]))):
        if not (isinstance(t, str) and t.isascii() and t.isdigit()):
            out["not_checked"].append("NOT CHECKED: ticket key %s is not a digit string (no order)" % _short(t))
            continue
        try:
            st, _prov = kv_ledger.row_engine_stage(r, t)
        except kv_ledger.NotChecked as e:
            out["not_checked"].append("NOT CHECKED: %s" % e)
            continue
        if st is None:
            continue      # not a row
        want = drift.STATUS["4R"] if r.get("sub_state") == "rework" else drift.STATUS[str(st)]
        b = board.get(t) if isinstance(board, dict) else None
        if b is None:
            out["not_on_board"].append(t)
            out["not_checked"].append("NOT CHECKED: ticket %s is not on the board (no order)" % t)
            continue
        if not isinstance(b, dict) or not isinstance(b.get("status"), str):
            out["not_checked"].append("NOT CHECKED: ticket %s: the board entry has no status text" % t)
            continue
        if b["status"] == want:
            out["same"] += 1
        elif not item_by_ticket.get(t):
            out["not_checked"].append("NOT CHECKED: ticket %s: no project item id on the board file (no order)" % t)
            continue
        else:
            out["orders"].append({"ticket": t, "field": "status", "frm": b["status"], "to": want, "item": item_by_ticket[t]})
        if options is not None:
            if not item_by_ticket.get(t):
                out["not_checked"].append("NOT CHECKED: ticket %s: no project item id on the board file (no order)" % t)
                continue
            kv_extra(t, r, st, b, item_by_ticket[t], options, teams, out)
    return out


def run_kv(kvl, board, item_by_ticket, options=None, teams=None):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come first as NOT CHECKED lines. Writes nothing."""
    rows = kvl.rows()
    out = kv_plan(rows, board, item_by_ticket, options, teams)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    return out


def main_kv(a, day):
    if a.apply:
        print("NOT CHECKED: --apply is not built for --kv")
        return 2
    items = shadow_daily.load_json(a.board_json) if a.board_json and os.path.isfile(a.board_json) else None
    board = shadow_daily.board_from_items(items)
    if board is None:
        print("NOT CHECKED: board_apply %s kv: the --board-json items are not there or not readable" % day)
        return 2
    options, opt_lines = None, []      # no --options: the Status only, as before
    if a.options:
        options, why = load_options_kv(a.options)
        if options is None:
            opt_lines.append("NOT CHECKED: the --options file is missing, unreadable or not a JSON object (%s): no Team or Release order is planned" % why)
    kvl = kv_ledger.cli_open("board-apply")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl, board, item_ids(items), options, item_teams(items))
        out["not_checked"] = opt_lines + out["not_checked"]
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print("board_apply %s kv would_set=%d same=%d not_on_board=%d not_checked=%d dry-run" % (day, len(out["orders"]), out["same"], len(out["not_on_board"]), len(out["not_checked"])))
    for o in out["orders"]:
        print("  would set ticket %s %s '%s' -> '%s' (item %s)" % (o["ticket"], o["field"], "(not set)" if o["frm"] is None else o["frm"], o["to"], o["item"]))
    for x in out["not_checked"]:
        print(x)
    print(KV_RELEASE_NOTE)
    return 2 if out["not_checked"] else 0


def stderr_notifier(ticket, reason):
    """Default notifier: one line to stderr. The real message goes through the caller's notifier (injected); tests pass a fake."""
    print("  refused %s: %s" % (ticket, reason), file=sys.stderr)


def main(argv=None, client=None, clock=None, notifier=None):
    rc = heartbeat.print_cron_if_asked("board_apply", argv, CHECKOUT)      # row 2033
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description="W9-4i: send the pending board orders")
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; plan only, dry; tower python only")
    ap.add_argument("--board-json")
    ap.add_argument("--status-field", type=int)
    ap.add_argument("--release-field", type=int)
    ap.add_argument("--team-field", type=int, help="the Team field id (NOT CHECKED, none hard-coded); without it a Team order is refused with its reason")
    ap.add_argument("--marker-field", type=int, help="the Board marker field id (NOT CHECKED, none hard-coded); without it a marker order is refused with its reason")
    ap.add_argument("--options", help="JSON file {\"status\": {text: option id}, \"release\": {...}, \"marker\": {\"red\": id, \"clear\": id}}")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv and (not a.db or not a.board_json or a.status_field is None or a.release_field is None):
        ap.error("--db, --board-json, --status-field and --release-field are required (or --kv with --board-json)")
    now = clock() if clock else datetime.datetime.now(DUBAI)
    day = now.strftime("%Y-%m-%d")
    if a.kv:
        return main_kv(a, day)
    items = shadow_daily.load_json(a.board_json) if os.path.isfile(a.board_json) else None
    if not os.path.isfile(a.db) or not isinstance(items, list):
        print("board_apply %s not_checked (the ledger file or the board items are not there)" % day)
        return 2
    options = {}
    if a.options:
        loaded = shadow_daily.load_json(a.options) if os.path.isfile(a.options) else None
        if isinstance(loaded, dict):
            options = loaded
    if a.apply and not (options and a.options):
        print("board_apply %s not_checked (the --options file is missing or unreadable; nothing sent)" % day)
        return 2
    field_ids = {"status": a.status_field, "release": a.release_field}
    if a.team_field is not None:
        field_ids["team"] = a.team_field
    if a.marker_field is not None:
        field_ids["marker"] = a.marker_field
    with tempfile.TemporaryDirectory() as d:
        path = a.db
        if not a.apply:
            path = os.path.join(d, "copy.db")
            shutil.copyfile(a.db, path)
        try:
            con = db.connect(path)
            con = con if db._is_notifier_file(con) else db.migrate(con)      # a file made only by notifier.open_outbox has the outbox and needs nothing else
            try:
                out = board_writer.send_pending(con, int(now.timestamp()), client or live_client, item_ids(items),
                                                field_ids, dry=not a.apply, options=options, notifier=notifier or stderr_notifier)
            finally:
                con.close()
        except sqlite3.Error as e:
            print("board_apply %s not_checked (the ledger could not be used: %s)" % (day, e))
            return 2
    for k, e in out["errors"]:
        print("  %s: %s" % (k, e), file=sys.stderr)
    print("board_apply %s sent=%d failed=%d pending=%d not_checked=%d %s" % (day, out["sent"], out["failed"], out["pending"], out["not_checked"], "applied" if a.apply else "dry-run"))
    return 2 if out["not_checked"] or out["failed"] else 0      # exit 2: a rejected row or an API-error row is not a clean run


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("board_apply", main, os.environ.get("BIFROST_HEARTBEATS")))
