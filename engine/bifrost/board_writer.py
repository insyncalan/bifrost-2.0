"""W9-4i: sends the pending BOARD_SET orders of the ledger outbox to the project #3 board through Dum-E.
Verb: Dum-E `project.field.set`, payload {project, item_id, field_id, value} (built in ONE place: payload()). The order carries {field: 'status'|'release', value: text}; the item id comes from the board items list (caller passes {ticket: item_id}) and the field ids from the caller ({'status': N, 'release': N}).
A row is marked 'sent' only when the client answers done/noop. A failed or raising client leaves the row 'pending' (attempts + 1) so a retry sends it again; the Dum-E key is the row's idem_key, so a retry is one request, and a 'sent' row is never sent again.
An order with an unknown field or a value the board does not take is rejected: status 'failed' (never retried), counted in not_checked. The module reads no clock (the caller passes now) and makes no call itself: the client is injected (the CLI wires dume_client.send).
LIMIT: the live Dum-E and the live board are NOT CHECKED: the tests use a fake client. NOT CHECKED: whether Dum-E takes the option NAME as value (here the text of the order is sent as is), and the real field ids."""
import re

from . import drift

RELEASE_RE = re.compile(r"v?\d+(\.\d+){0,3}")


def check(order):
    """-> None when the order can be sent, else the reason it is rejected."""
    f, v = order.get("field"), order.get("value")
    if f == "status":
        return None if v in drift.STATUS.values() else "unknown status value %r" % (v,)
    if f == "release":
        return None if isinstance(v, str) and RELEASE_RE.fullmatch(v) else "unknown release value %r" % (v,)
    return "unknown field %r" % (f,)


def payload(item_id, field_id, value):
    return {"project": 3, "item_id": str(item_id), "field_id": int(field_id), "value": value}


def send_pending(con, now, client, item_ids, field_ids, dry=False):
    """client(op, payload, key) -> result dict with 'status'. -> {sent, failed, pending, not_checked, errors}. dry: nothing is called or written; the rows that would go stay counted as pending."""
    import json
    sent = failed = 0
    bad, errors = [], []
    rows = con.execute("SELECT id, ticket, payload, idem_key FROM outbox WHERE kind = 'BOARD_SET' AND status = 'pending' ORDER BY id").fetchall()
    for r in rows:
        try:
            order = json.loads(r["payload"])
            why = check(order) if isinstance(order, dict) else "order is not an object"
        except ValueError:
            why = "order is not JSON"
        if why:
            bad.append((r["idem_key"], why))
            if not dry:
                con.execute("UPDATE outbox SET status = 'failed', updated_ts = ? WHERE id = ?", (now, r["id"]))
            continue
        if dry:
            continue
        item, fid = item_ids.get(str(r["ticket"])), field_ids.get(order["field"])
        err = None
        if item is None or fid is None:
            err = "no item id" if item is None else "no field id for " + order["field"]
        else:
            try:
                res = client("project.field.set", payload(item, fid, order["value"]), r["idem_key"])
                if (res or {}).get("status") not in ("done", "noop"):
                    err = "client said %s" % ((res or {}).get("status"),)
            except Exception as e:      # noqa: BLE001  (a client that raises is a failed row)
                err = "client raised %s" % (str(e)[:100],)
        if err:
            failed += 1
            errors.append((r["idem_key"], err))
            con.execute("UPDATE outbox SET attempts = attempts + 1, updated_ts = ? WHERE id = ?", (now, r["id"]))
        else:
            sent += 1
            con.execute("UPDATE outbox SET status = 'sent', attempts = attempts + 1, updated_ts = ? WHERE id = ?", (now, r["id"]))
    pending = con.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'BOARD_SET' AND status = 'pending'").fetchone()[0] - (len(bad) if dry else 0)
    return {"sent": sent, "failed": failed, "pending": pending, "not_checked": len(bad), "errors": errors + bad}
