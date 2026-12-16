#!/usr/bin/env python3
"""merge_tick --kv --events FILE: the live merge tick (no shadow). FILE is a json list of collector events (the shape collector._ev makes); every github MERGED event is written to the KV
(merge_event.kv_merge_tick, live=True: one compare-and-set write per ticket, KV stage 7 + gh_state, never a raw overwrite, never sqlite). A merge the KV refuses (numbering-2 row, a stage the table cannot take to 5,
a guard refusal, a pr that is not the row's) is listed as not checked and retried next run; a ticket already merged writes 0. Exit 0 = every event written or already there, 2 = anything NOT CHECKED or the KV not reachable.
The KV is opened with kv_ledger.cli_open('merge-tick') (tower python); no KV = one line, exit 2, no fallback. Never calls GitHub.
BOARD SWEEPER (row 1883; a card whose Status maps through seed_stage.DIRECT to engine 5 or more is never moved: no order, no call; ahead of the row = NOT CHECKED): with --board-json FILE (the Dum-E read project.items.3) the tick, after the merges, re-derives the board orders from the KV rows at engine 5/6 (KV 7) whose board Status is not '5 Merged' (board_apply.kv_plan), key BOARD_SET:<ticket>:status:merged:<merge_sha8>, payload board_writer.payload(item id, --status-field, option id of '5 Merged' in --options {"status": {text: id}}). Dry by default (lists the orders, sends nothing); --send calls Dum-E project.field.set through board_apply.live_client (Dum-E dedups by key); a lost order is derived again at the next run. A row with no merge sha, an unknown option id, a failed or raising client is NOT CHECKED (exit 2), the rest go on. The sweeper reads the KV rows only: it never writes the KV. LIMIT: live Dum-E, the real field and option ids are NOT CHECKED here. LIMIT: not run against the live KV (NOT CHECKED); shadow exists only as a test hook of kv_merge_tick."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import board_writer, drift, kv_ledger, merge_event, seed_stage  # noqa: E402
import kv_write_open  # noqa: E402
import board_apply  # noqa: E402
import shadow_daily  # noqa: E402
import exit_tick  # noqa: E402

NAME = "merge-tick"


def resolve_tickets(events, rows):
    """Row 2197. The ticket of each github MERGED event is the KV row whose pr field equals the event's pr (row 2196 writes it); the event's own ticket (the branch path, as before) is the fallback only when no row holds that pr.
    -> (events, blocked): `events` is a list of the same length and order (a MERGED event with exactly one matching row and no ticket gets a copy with ticket set to that row; the input events are never changed); `blocked` is {index: {ticket, rows, why}} (rows = the rows the clash names; prune_resolved drops the event once all of them are merged) for an event that must not be offered to the writer:
    the event's ticket names another row than the pr field (both named), two or more rows hold the pr, or no row holds the pr and the event has no ticket (PR named). Only a whole-number pr from 1 to merge_event.PR_MAX counts on either side ('', 0, None, '7 ', a list, a bool, a float, a huge int match nothing).
    The rows are read here and nothing is written; the move itself stays in kv_merge_tick (the guarded writer)."""
    if rows is not None and not isinstance(rows, dict):
        raise kv_ledger.NotChecked("NOT CHECKED: the KV rows are not a mapping (%s): no merge decided, nothing written" % type(rows).__name__)
    by_pr = {}
    for t, r in (rows or {}).items():
        v = r.get("pr") if isinstance(r, dict) else None
        if merge_event._pr(v):
            by_pr.setdefault(v, []).append(str(t).strip())
    out, blocked = [], {}
    for i, e in enumerate(events):
        out.append(e)
        if not (isinstance(e, dict) and e.get("name") == "MERGED" and e.get("source") == "github"):
            continue
        pr = e.get("pr")
        hit = by_pr.get(pr, []) if merge_event._pr(pr) else []
        own = e.get("ticket")
        own = own.strip() if isinstance(own, str) and own.strip() else None
        if len(hit) > 1:
            blocked[i] = {"ticket": own, "rows": sorted(set(hit) | ({own} if own else set())), "why": "PR %s: %d rows hold this pr (%s): not decided, no row moved" % (pr, len(hit), ", ".join(sorted(hit)))}
        elif hit and own is not None and own != hit[0]:
            blocked[i] = {"ticket": hit[0], "rows": sorted({hit[0], own}), "why": "PR %s: the KV pr field names row %s but the event names row %s: not decided, no row moved" % (pr, hit[0], own)}
        elif hit:
            out[i] = dict(e, ticket=hit[0])
        elif own is None:
            blocked[i] = {"ticket": None, "rows": [], "why": ("PR %s: no KV row holds this pr and the event names no ticket: not decided, no row moved" % pr) if merge_event._pr(pr) else ("PR value %s is not a whole number and the event names no ticket: not decided, no row moved" % repr(pr)[:40])}
    return out, blocked


def lines(rep):
    out = ["merge tick written=%d checked=%d ignored=%d not_checked=%d" % (rep["writes"], len(rep["checked"]), rep.get("ignored", 0), len(rep["not_checked"]))]
    for x in rep["not_checked"]:
        if x["ticket"] is None and str(x["why"]).startswith("PR "):      # a blocked event with no ticket: the why names the PR, no "ticket None"
            out.append("NOT CHECKED: %s" % x["why"])
        else:
            out.append("NOT CHECKED: ticket %s: %s" % (x["ticket"], x["why"]))
    return out


def good_evidence(v):
    """Row 2183: the merge sha of a MERGED event is a str of exactly 40 lowercase hex characters; anything else (a list, None, 'x') can never be written."""
    return isinstance(v, str) and len(v) == 40 and all(c in "0123456789abcdef" for c in v)


def bad_evidence(events, blocked):
    """{index: {ticket, rows, why}} of the github MERGED events (not already blocked) whose evidence is not a 40-hex sha: refused before the writer, no row moved."""
    out = {}
    for i, e in enumerate(events):
        if i in blocked or not (isinstance(e, dict) and e.get("name") == "MERGED" and e.get("source") == "github") or good_evidence(e.get("evidence")):
            continue
        t = e.get("ticket")
        t = t.strip() if isinstance(t, str) and t.strip() else None
        why = "the merge evidence is not a 40-character hex sha (type %s): refused, no row moved" % type(e.get("evidence")).__name__
        out[i] = {"ticket": t, "rows": [], "why": why if t else "PR %s: %s" % (e.get("pr"), why)}
    return out


def sweep(rows, board, item_by_ticket, status_field, options, client, send, dups=frozenset()):
    """The board sweeper (row 1883). Re-derives the '5 Merged' Status orders from the KV rows at engine 5/6 (KV 7) whose board Status is not '5 Merged', through board_apply.kv_plan (its stage->status table is drift.STATUS; none is copied here).
    key BOARD_SET:<ticket>:status:merged:<merge_sha8> (sha8 of the row's gh_state.merge_sha; no merge sha = NOT CHECKED, no order); order {field: status, value: '5 Merged'}; sent through board_writer.payload(item, status_field, option id) by client(op, payload, key) (Dum-E dedups by key). send False = dry: nothing is called.
    Reads no KV, writes no KV, no sqlite; the only side effect is the injected client. -> {"orders": [{ticket, key, order, item, payload, state}], "sent", "same", "not_checked": [text]}; state is would_send | sent | failed. A lost order is derived again at the next run (the board still shows the old Status)."""
    out = {"orders": [], "sent": 0, "same": 0, "not_checked": []}
    merged = {}
    for t, r in rows.items():
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked:
            continue      # board_apply.kv_plan would list it too; the KV tick lists a bad row
        if st not in (5, 6):
            continue
        if str(t).strip() in dups:      # row 2183: two cards for one ticket: the card to move is unknown, so no order for it
            out["not_checked"].append("NOT CHECKED: ticket %s: more than one board card (no order)" % t)
            continue
        g0 = r.get("gh_state") if isinstance(r.get("gh_state"), dict) else {}
        sha0 = g0.get("merge_sha")
        if sha0 is not None and not (isinstance(sha0, str) and 8 <= len(sha0) <= 40 and all(c in "0123456789abcdef" for c in sha0)):      # row 2242: a PRESENT merge sha is a str of 8 to 40 lowercase hex characters, whatever the board card says; anything else is NOT CHECKED (the type is named, never the value), no order
            out["not_checked"].append("NOT CHECKED: ticket %s: the merge sha is not 8 to 40 lowercase hex characters (type %s) (no order)" % (t, type(sha0).__name__))
            continue
        b = board.get(t) if isinstance(board, dict) else None
        bs = b.get("status") if isinstance(b, dict) else None
        cs = seed_stage.DIRECT.get(bs) if isinstance(bs, str) else None      # the card's engine stage through seed_stage.DIRECT (old and live names); an unmapped text = None = the order is built as before
        if cs is not None and cs >= 5:      # a card already at 5 Merged or beyond (old '7 Merged', '8 Released' too): never moved, no order, no call
            if cs > st:
                out["not_checked"].append("NOT CHECKED: ticket %s: the board card is ahead of 5 Merged (%s); never moved" % (t, bs))
            else:
                out["same"] += 1
            continue
        merged[t] = r
    plan = board_apply.kv_plan(merged, board, item_by_ticket)
    out["same"] += plan["same"]
    out["not_checked"] += plan["not_checked"]
    want = drift.STATUS["5"]
    for o in plan["orders"]:
        if o["to"] != want:      # a rework row plans another Status; this sweeper only orders the merge
            continue
        t = o["ticket"]
        g = merged[t].get("gh_state") if isinstance(merged[t].get("gh_state"), dict) else {}
        sha = g.get("merge_sha")
        if sha is None:
            if merged[t].get("pr") is None and g.get("pr") is None:      # a shipped record row: no PR, so no file change and no merge sha is expected; no order, not a NOT CHECKED line
                continue
            out["not_checked"].append("NOT CHECKED: ticket %s: no merge sha on the row (no order)" % t)
            continue
        key = "BOARD_SET:%s:status:merged:%s" % (t, sha[:8])
        fmap = (options or {}).get("status")
        opt = fmap.get(want) if isinstance(fmap, dict) else None
        e = {"ticket": t, "key": key, "order": {"field": "status", "value": want}, "item": o["item"], "state": "would_send"}
        if send and status_field is None or send and (not isinstance(opt, str) or not opt):
            out["not_checked"].append("NOT CHECKED: ticket %s: no %s for status %s (no order)" % (t, "status field id" if status_field is None else "option id", want))
            continue
        e["payload"] = board_writer.payload(o["item"], status_field, opt) if status_field is not None and isinstance(opt, str) and opt else None
        if send:
            try:
                res = client("project.field.set", e["payload"], key)
                ok = (res or {}).get("status") in ("done", "noop")
                why = "client said %s" % ((res or {}).get("status"),)
            except Exception as ex:      # noqa: BLE001  (a client that raises is listed, the rest go on)
                ok, why = False, "client raised %s" % str(ex)[:100]
            e["state"] = "sent" if ok else "failed"
            if ok:
                out["sent"] += 1
            else:
                out["not_checked"].append("NOT CHECKED: ticket %s: %s (retried at the next run)" % (t, why))
        out["orders"].append(e)
    return out


def sweep_lines(sw, send):
    out = ["board sweep %s orders=%d sent=%d same=%d not_checked=%d" % ("send" if send else "dry-run", len(sw["orders"]), sw["sent"], sw["same"], len(sw["not_checked"]))]
    for e in sw["orders"]:
        out.append("  %s ticket %s key %s value '%s' (item %s)" % ("sent" if e["state"] == "sent" else "FAILED" if e["state"] == "failed" else "would send", e["ticket"], e["key"], e["order"]["value"], e["item"]))
    out += sw["not_checked"]
    if not send:
        out.append("dry: nothing was sent to the board (add --send)")
    return out


def main(argv=None, opener=None, client=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--events")
    ap.add_argument("--board-json", help="the project items list (Dum-E project.items.3); turns the board sweeper on")
    ap.add_argument("--status-field", type=int, help="the Status field id (none hard-coded); needed with --send")
    ap.add_argument("--options", help="JSON file {\"status\": {text: option id}}; needed with --send")
    ap.add_argument("--send", action="store_true", help="send the sweeper orders through Dum-E project.field.set (default: dry)")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.events:
        print("usage: --events FILE is required", file=sys.stderr)
        return 2
    try:
        evs = exit_tick._load(a.events)
        if not isinstance(evs, list):
            raise ValueError("events must be a list")
    except (OSError, ValueError) as e:
        print("NOT CHECKED: events file: %s" % e, file=sys.stderr)
        return 2
    board = items = options = None
    if a.send and not a.board_json:
        print("usage: --send needs --board-json", file=sys.stderr)
        return 2
    if a.board_json:
        items = shadow_daily.load_json(a.board_json) if os.path.isfile(a.board_json) else None
        board = shadow_daily.board_from_items(items)
        if board is None:
            print("NOT CHECKED: board sweep: the --board-json items are not there or not readable (nothing swept, nothing written)")
            return 2
        if a.options:
            loaded = shadow_daily.load_json(a.options) if os.path.isfile(a.options) else None
            options = loaded if isinstance(loaded, dict) else None
        if a.send and (a.status_field is None or not options):
            print("NOT CHECKED: board sweep: --send needs --status-field and a readable --options file (nothing sent, nothing written)")
            return 2
    kvl = (opener or kv_write_open.open_for_write)(NAME)      # row 2361: this tool has no dry mode, every --kv run is a live writer: the Dum-E stage_sender
    if kvl is None:
        return 2
    try:
        evs2, blocked = resolve_tickets(evs, kvl.rows())
        blocked.update(bad_evidence(evs2, blocked))
        rep = merge_event.kv_merge_tick(kvl, [e for i, e in enumerate(evs2) if i not in blocked])
        rep["not_checked"] = [{k: x for k, x in v.items() if k != "rows"} for v in blocked.values()] + rep["not_checked"]
        sw = sweep(kvl.rows(), board, board_apply.item_ids(items), a.status_field, options, client or board_apply.live_client, a.send, dups=shadow_daily.duplicate_cards(items)) if board is not None else None
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print("\n".join(lines(rep)))
    if sw is not None:
        print("\n".join(sweep_lines(sw, a.send)))
        rep["board_orders"] = sw["orders"]
    return 2 if rep["not_checked"] or (sw is not None and sw["not_checked"]) else 0


if __name__ == "__main__":
    sys.exit(main())
