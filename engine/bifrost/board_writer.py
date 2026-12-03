"""W9-4i: sends the pending BOARD_SET orders of the ledger outbox to the project #3 board through Dum-E.
Verb: Dum-E `project.field.set`, payload {project, item_id, field_id, value} (built in ONE place: payload()). The order carries {field: 'status'|'release'|'marker', value: text}; the item id comes from the board items list (caller passes {ticket: item_id}), the field ids from the caller ({'status': N, 'release': N}) and the option ids from the caller ({'status': {text: option_id}, 'release': {text: option_id}}).
Dum-E takes the OPTION ID as `value`, never the option text: the text of the order is mapped to its option id before the call. A text with no mapping is a failed row (stays pending, NO client call, error 'no option id for <field> <text>'): the text is never sent and an id is never guessed. The item id must be a non-empty all-digits string/int or start with PVTI_ (Dum-E refuses an empty or unexpanded one such as '{item}'); else the row is failed, pending, no client call.
Field ids seen in old files, NOT trusted and possibly STALE: status 434047101 (old board file), release 434047224 (rest id from a 25-11 file). They are not in the code; pass them with --status-field / --release-field.
A row is marked 'sent' only when the client answers done/noop. A failed or raising client leaves the row 'pending' (attempts + 1) so a retry sends it again; the Dum-E key is the row's idem_key, so a retry is one request, and a 'sent' row is never sent again.
An order with an unknown field or a value the board does not take is rejected: status 'failed' (never retried), counted in not_checked. The module reads no clock (the caller passes now) and makes no call itself: the client is injected (the CLI wires dume_client.send).
LIMIT: the live Dum-E and the live board are NOT CHECKED: the tests use a fake client. NOT CHECKED: the real option ids and the real field ids."""
import re

from . import drift

MARKER_VALUES = ("red", "clear")
RELEASE_RE = re.compile(r"v?[0-9]+(\.[0-9]+){0,3}")


def check(order):
    """-> None when the order can be sent, else the reason it is rejected."""
    f, v = order.get("field"), order.get("value")
    if f == "status":
        return None if v in drift.STATUS.values() else "unknown status value %r" % (v,)
    if f == "team":
        return None if isinstance(v, str) and v.strip() else "unknown team value %r" % (v,)
    if f == "release":
        return None if isinstance(v, str) and RELEASE_RE.fullmatch(v) else "unknown release value %r" % (v,)
    if f == "marker":      # P0 1796: red on a ticket sent back at hour 5; "clear" when it re-enters Build. NOT CHECKED: which real board field holds it (Q1: the board owner adds it if none fits)
        return None if v in MARKER_VALUES else "unknown marker value %r" % (v,)
    return "unknown field %r" % (f,)


def payload(item_id, field_id, value):
    return {"project": 3, "item_id": str(item_id), "field_id": int(field_id), "value": value}


def valid_item_id(item):
    """True for a numeric item id (digits) or a PVTI_ node id; False for None, '', unexpanded '{item}', text."""
    if isinstance(item, bool):
        return False
    if isinstance(item, int):
        return item >= 0
    return isinstance(item, str) and item.isascii() and (item.isdigit() or (item.startswith("PVTI_") and len(item) > 5 and all(c.isalnum() or c in "_-" for c in item[5:])))


def send_pending(con, now, client, item_ids, field_ids, dry=False, options=None, notifier=None):
    """client(op, payload, key) -> result dict with 'status'. -> {sent, failed, pending, not_checked, errors}. dry: nothing is called or written; the rows that would go stay counted as pending.
    notifier(ticket, reason): told once per refused row (no item id, no field id, no option id, bad id, client failure); a notifier that raises never stops the run."""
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
        fmap = (options or {}).get(order["field"])
        opt = fmap.get(order["value"]) if isinstance(fmap, dict) else None
        err = None
        if item is None:
            err = "no item id"
        elif not valid_item_id(item):
            err = "bad item id %r" % (item,)
        elif fid is None:
            err = "no field id for " + order["field"]
        elif not isinstance(opt, str) or not opt:
            err = "no option id for %s %s" % (order["field"], order["value"])
        else:
            try:
                res = client("project.field.set", payload(item, fid, opt), r["idem_key"])
                if (res or {}).get("status") not in ("done", "noop"):
                    err = "client said %s" % ((res or {}).get("status"),)
            except Exception as e:      # noqa: BLE001  (a client that raises is a failed row)
                err = "client raised %s" % (str(e)[:100],)
        if err:
            failed += 1
            errors.append((r["idem_key"], err))
            if notifier is not None:
                try:
                    notifier(r["ticket"], err)
                except Exception:      # noqa: BLE001  (a broken notifier must not stop the sending)
                    pass
            con.execute("UPDATE outbox SET attempts = attempts + 1, updated_ts = ? WHERE id = ?", (now, r["id"]))
        else:
            sent += 1
            con.execute("UPDATE outbox SET status = 'sent', attempts = attempts + 1, updated_ts = ? WHERE id = ?", (now, r["id"]))
    pending = con.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'BOARD_SET' AND status = 'pending'").fetchone()[0] - (len(bad) if dry else 0)
    return {"sent": sent, "failed": failed, "pending": pending, "not_checked": len(bad), "errors": errors + bad}
