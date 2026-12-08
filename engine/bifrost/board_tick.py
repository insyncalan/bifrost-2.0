"""G11 row board tick (PURE): the plan that makes the board Status follow the ledger (row 2255: forward, back and clear). Reads nothing, writes nothing; the one side effect is the injected client of send_orders.
ONE name table (RANK): seed_stage.DIRECT (old and live names) + drift.STATUS inverted ('4 Rework' reads as 4) + seed_stage.READY_NAMES + '0 Ticket review' -> the engine stage the card text stands for.
plan(): one forward order per card whose rank is LOWER than the ledger rank; one BACK order (to the Status the ledger implies, key BOARD_SET:<ticket>:back:<word>:<marker>) per card whose rank is HIGHER; one CLEAR order (key BOARD_SET:<ticket>:clear:<Status text, spaces as _>) per board card with a Status, no KV row, a good KV read and one card only (never a card with an empty Status); same rank = same; an unknown text on a card with a ledger row, a card missing = NOT CHECKED, never an order. The forward key is BOARD_SET:<ticket>:status:<word>:<marker>
(word 'merged' for 5 as the merge sweep; marker = sha8 of the merge sha for 5 and 6, the row's LEDGER REVISION (get(ticket) of the opened KVLedger) for 0 to 4 and 4R: a stage move does not rewrite ts, a revisit of one stage has a new revision). LIMIT: the live option names, ids and the Dum-E allow rule are NOT CHECKED."""
import hashlib

from . import board_writer, drift, kv_ledger, seed_stage

RANK = dict(seed_stage.DIRECT)
for _k, _v in drift.STATUS.items():
    RANK[_v] = 4 if _k == "4R" else int(_k)
for _n in seed_stage.READY_NAMES:
    RANK[_n] = 1
RANK["0 Ticket review"] = 0
WORD = {"0": "backlog", "1": "ready", "2": "build", "3": "qa", "4": "ready_to_merge", "4R": "rework", "5": "merged", "6": "released"}


def ledger_status(row, stage):
    """-> (status text, stage word) the row implies."""
    k = "4R" if row.get("sub_state") == "rework" else str(stage)
    return drift.STATUS[k], WORD[k]


def marker_of(row, stage, revision=None):
    """-> (marker, why): the merge sha8 for engine 5 and 6, the row's ledger revision (a whole number) otherwise; (None, why) when the row does not carry it. revision = a callable ticket-free here: the caller passes the number or None."""
    if stage >= 5:
        g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
        sha = g.get("merge_sha")
        return (sha[:8], None) if isinstance(sha, str) and len(sha) >= 8 else (None, "no merge sha on the row (no order)")
    if isinstance(revision, int) and not isinstance(revision, bool) and revision >= 0:
        return str(revision), None
    return None, "no ledger revision for the row (no order)"


def _revision(revisions, t):
    """The revision of ticket t from a map or a callable; None when it cannot be read (never raises)."""
    try:
        return revisions(t) if callable(revisions) else (revisions or {}).get(t)
    except Exception:      # noqa: BLE001  (an unreadable revision is NOT CHECKED for that ticket)
        return None


def _sort(t):
    return (len(str(t)), str(t))


def plan(rows, board, item_by_ticket, skip=(), revisions=None, dups=()):
    """rows {ticket: KV row}, board {ticket: {"status"}} (shadow_daily.board_from_items), item_by_ticket {ticket: item id} (board_apply.item_ids); skip = tickets whose KV read failed (not listed as board-only); revisions = {ticket: ledger revision} or a callable ticket -> revision (read only; asked only for a card that would get an order at engine 0 to 4); dups = tickets with more than one card (no order).
    -> {"orders": [{ticket, key, frm, to, item}], "same": n, "ahead": n, "not_checked": [text]}. Never raises, never writes."""
    out = {"orders": [], "same": 0, "ahead": 0, "back": 0, "clear": 0, "not_checked": []}
    nc = out["not_checked"]
    if not isinstance(rows, dict) or not isinstance(board, dict):
        nc.append("NOT CHECKED: the KV rows or the board are not readable (nothing planned)")
        return out
    if not isinstance(item_by_ticket, dict):
        item_by_ticket = {}
    for t, r in sorted(rows.items(), key=lambda kv: _sort(kv[0])):
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % e)
            continue
        if st is None:
            nc.append("NOT CHECKED: ticket %s: the KV row is not an object (no order)" % t)
            continue
        want, word = ledger_status(r, st)
        b = board.get(t)
        if t in dups:
            nc.append("NOT CHECKED: ticket %s: more than one card on the board (no order)" % t)
            continue
        if b is None:
            nc.append("NOT CHECKED: ticket %s: not on the board (no card is created)" % t)
            continue
        text = b.get("status") if isinstance(b, dict) else None
        if not isinstance(text, str):
            nc.append("NOT CHECKED: ticket %s: the board entry has no status text" % t)
            continue
        rank = RANK.get(text)
        if rank is None:
            nc.append("NOT CHECKED: ticket %s: board status '%s' has no stage" % (t, text))
            continue
        kind = "forward"
        if rank > RANK[want]:
            out["ahead"] += 1
            kind = "back"
        elif rank == RANK[want]:
            out["same"] += 1
            continue
        item = item_by_ticket.get(t)
        if not item:
            nc.append("NOT CHECKED: ticket %s: no project item id on the board file (no order)" % t)
            continue
        if not board_writer.valid_item_id(item):
            nc.append("NOT CHECKED: ticket %s: bad item id %r (no order)" % (t, item))
            continue
        mk, why = marker_of(r, st, None if st >= 5 else _revision(revisions, t))
        if mk is None:
            nc.append("NOT CHECKED: ticket %s: %s" % (t, why))
            continue
        if kind == "back":
            out["back"] += 1
            key = "BOARD_SET:%s:back:%s:%s" % (t, word, mk)
        else:
            key = "BOARD_SET:%s:status:%s:%s" % (t, word, mk)
        out["orders"].append({"ticket": t, "kind": kind, "key": key, "frm": text, "to": want, "item": item})
    for t in sorted(board, key=_sort):
        if t in rows or t in skip:
            continue
        b = board[t]
        text = b.get("status") if isinstance(b, dict) else None
        if t in dups:
            nc.append("NOT CHECKED: ticket %s: on the board, no KV row, more than one card (no clear)" % t)
        elif not isinstance(text, str) or not text.strip():
            continue      # no Status: nothing to clear
        elif not item_by_ticket.get(t) or not board_writer.valid_item_id(item_by_ticket.get(t)):
            nc.append("NOT CHECKED: ticket %s: on the board, no KV row, no usable project item id (no clear)" % t)
        else:
            out["clear"] += 1
            out["orders"].append({"ticket": t, "kind": "clear", "key": "BOARD_SET:%s:clear:%s" % (t, "_".join(text.split())), "frm": text, "to": None, "item": item_by_ticket[t]})
    return out


def send_orders(orders, status_field, options, client, max_orders):
    """Sends the first max_orders orders by client(op, payload, key); a client that raises or does not say done/noop, or a TO text with no option id, fails that order only.
    -> {"sent": n, "deferred": n, "failed": [text], "states": {ticket: sent|failed|deferred|held_probe}}."""
    res = {"sent": 0, "deferred": 0, "failed": [], "states": {}}
    fmap = (options or {}).get("status")
    clear_refused = None      # the first clear the verb did not take (NOT CHECKED line, never retried)
    probe_sent = False      # row 2255 AP6: after the FIRST clear call (done or refused) no further clear is called this run
    for i, o in enumerate(orders):
        t = o["ticket"]
        clear = o.get("kind") == "clear"
        if clear and probe_sent and not clear_refused:
            res["states"][t] = "held_probe"      # listed 'would clear (probe already sent)', 0 calls, not failed
            continue
        if i >= max_orders:
            res["deferred"] += 1
            res["states"][t] = "deferred"
            continue
        opt = fmap.get(o["to"]) if isinstance(fmap, dict) and not clear else None
        if clear and clear_refused:
            why = "clear of status '%s' not sent: %s" % (o["frm"], clear_refused)
        elif not clear and (not isinstance(opt, str) or not opt):
            why = "no option id for status '%s' (no call)" % o["to"]
        else:
            try:
                pl = dict(board_writer.payload(o["item"], status_field, None), clear=True) if clear else board_writer.payload(o["item"], status_field, opt)
                if clear:
                    del pl["value"]
                probe_sent = probe_sent or clear
                r = client("project.field.set", pl, o["key"])
                why = None if (r or {}).get("status") in ("done", "noop") else "client said %s (retried at the next run)" % ((r or {}).get("status"),)
            except Exception as e:      # noqa: BLE001  (a client that raises is listed, the rest go on)
                why = "client raised %s (retried at the next run)" % str(e)[:100]
            if clear and why:
                why = "clear of status '%s': %s" % (o["frm"], why)
                clear_refused = "NOT CHECKED: Dum-E project.field.set did not take the first clear (no further clear is called this run)"
        res["states"][t] = "failed" if why else "sent"
        if why:
            res["failed"].append("NOT CHECKED: ticket %s: %s" % (t, why))
        else:
            res["sent"] += 1
    return res


def send_team_orders(con, now, client, item_ids, team_field, options, dry=False):
    """The Team orders queued in the outbox file (board_extra.queue_team) go out through board_writer.send_pending: one send per key (a sent row is never sent again), a missing field id, option id or item id is a refused row with its reason.
    -> {"sent": n, "failed": [text], "pending": n}."""
    from . import board_writer
    fields = {"team": team_field} if team_field is not None else {}
    r = board_writer.send_pending(con, now, client, item_ids, fields, dry=dry, options=options)
    return {"sent": r["sent"], "pending": r["pending"], "failed": ["NOT CHECKED: team order %s: %s" % (k, why) for k, why in r["errors"]]}
