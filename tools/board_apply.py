#!/usr/bin/env python3
"""W9-4i: sends the pending BOARD_SET orders (put in the outbox by drift_daily --apply) to the board through Dum-E project.field.set. Prints ONE line: board_apply DAY sent=N failed=N pending=N not_checked=N (applied|dry-run).

    python3 tools/board_apply.py --db LEDGER --board-json ITEMS.json --status-field ID --release-field ID [--options FILE] [--apply]

Without --apply it runs on a COPY of the ledger, calls Dum-E not at all and the file is not touched. --board-json is the project items list (each item's "id" is the item id). --options is JSON {"status": {"<text>": "<option id>"}, "release": {...}}: Dum-E takes the option id as value, never the text; a text with no mapping is a failed row, pending, no call. Exit 0 = ran, 2 = NOT CHECKED (no ledger, board file unreadable, a rejected order, --apply with a missing/unreadable --options file: nothing sent).
LIMIT: the field ids may be stale; none is hard-coded.
LIMIT: live Dum-E, the live board and the real field ids are NOT CHECKED; the tests use a fake client."""
import argparse
import datetime
import os
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import board_writer, db  # noqa: E402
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


def stderr_notifier(ticket, reason):
    """Default notifier: one line to stderr. The real message goes through the caller's notifier (injected); tests pass a fake."""
    print("  refused %s: %s" % (ticket, reason), file=sys.stderr)


def main(argv=None, client=None, clock=None, notifier=None):
    ap = argparse.ArgumentParser(description="W9-4i: send the pending board orders")
    ap.add_argument("--db", required=True)
    ap.add_argument("--board-json", required=True)
    ap.add_argument("--status-field", type=int, required=True)
    ap.add_argument("--release-field", type=int, required=True)
    ap.add_argument("--team-field", type=int, help="the Team field id (NOT CHECKED, none hard-coded); without it a Team order is refused with its reason")
    ap.add_argument("--options", help="JSON file {\"status\": {text: option id}, \"release\": {...}}")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    now = clock() if clock else datetime.datetime.now(DUBAI)
    day = now.strftime("%Y-%m-%d")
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
    with tempfile.TemporaryDirectory() as d:
        path = a.db
        if not a.apply:
            path = os.path.join(d, "copy.db")
            shutil.copyfile(a.db, path)
        try:
            con = db.migrate(db.connect(path))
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
