"""exit_tick --kv (row NEW-N1a): the KV source and the KV writer of tools/exit_tick.py (kept here so exit_tick.py itself names no KV module: engine/tests/test_g11_v1_exit_writer.py pins that).
exit_tick.main hands every --kv run to main_kv. The signal checks, the driver call, the job writer and the report are exit_tick's own."""
import os
import sys
import time
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
sys.path.insert(0, str(Path(HERE).parent / "engine"))
import exit_tick as et  # noqa: E402
from bifrost import exit_driver, kv_ledger, notifier  # noqa: E402
import kv_write_open  # noqa: E402
import nocode_route  # noqa: E402

KV_BY, KV_CMD = "exit-tick", "exit-tick"
KV_WRITER_NAME = "kv-move+outbox-job"
QA_ASSIGNEE = "hawkeye"      # row 2374: the QA server, set on the row in the same move 2 -> 3
KV_NO_MOVE = "the KV move 2 -> 3 wrote nothing"


class KvStop(Exception):
    """a KV move that did not happen: its text is the NOT CHECKED reason"""


def kv_writer(kvl, revs, put):
    """-> write(item) for --kv --apply: a pass is ONE guarded kvl.move 2 -> 3 at the revision read (revs {ticket: revision}); a move that was not applied, a changed revision or a refusing guard raises KvStop (no done pair, no job row).
    A fail writes no move: put(item) (outbox_job_writer) writes its job row only. item: {ticket, event, job|None}; a junk item raises ValueError."""
    def write(item):
        if not isinstance(item, dict) or not isinstance(item.get("event"), dict):
            raise ValueError("not an item")
        t, ev = item.get("ticket"), item["event"]
        head = ev.get("head")
        if not (isinstance(t, str) and t.strip()) or not (isinstance(head, str) and et.SHA40.match(head)):
            raise ValueError("item needs a ticket and a 40-hex head")
        if ev.get("result") != "pass":
            put(item)
            return
        try:
            got = kvl.move(t, "3", cmd=KV_CMD, reason="BUILD_EXIT_CHECKED pass head %s" % head[:8], apply=True, if_rev=revs.get(t), fields={"qa_assignee": QA_ASSIGNEE})      # row 2374: the QA server owns the row at stage 3; the builder owner is not touched
        except kv_ledger.NotChecked as e:
            msg = str(e)
            msg = msg[len("NOT CHECKED: "):] if msg.startswith("NOT CHECKED: ") else msg
            raise KvStop(msg) from None
        if not got.get("applied"):
            raise KvStop(KV_NO_MOVE)
    return write


def kv_tickets(kvl, events, labels_of=None, donecheck_dir=nocode_route.DEFAULT_DIR):
    """Row 2392: labels_of (ticket -> issue label names or None) and donecheck_dir are optional; left out, nothing changes. A ticket with the no-code label, a valid Romanoff done-check line and NO READY_FOR_QA event gets the extra key `no_code` (the head8); the ticket with a PR event keeps the PR route.
    -> (tickets, revs, not_checked lines): the --kv source. tickets: one entry per KV row at engine stage 2 (the revision is read per row with kvl.get; a row that is no longer at stage 2 then is left out), ready_for_qa from the run log events,
    builder from the row field. A key whose read failed and a row outside the stage rules are listed as NOT CHECKED lines. Raises kv_ledger.NotChecked."""
    rows = kvl.rows()
    stages, outside = kv_ledger.engine_stages_split(rows)
    lines = kvl.failed_lines() + kv_ledger.outside_lines(outside)
    tickets, revs = {}, {}
    for t in sorted((t for t, st in stages.items() if st == exit_driver.STAGE), key=lambda x: (len(str(x)), str(x))):
        got = kvl.get(t)
        if got is None:
            continue
        try:
            if kv_ledger.engine_view(got[0])[0] != exit_driver.STAGE:
                continue
        except kv_ledger.NotChecked as e:      # the row was rewritten outside the numbering between the two reads (row 1878 step 6b): left out, said
            lines.append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        b = kv_ledger.field_of(got[0], "builder")
        sig, why = et._signal_of(events.get(t), t)
        h8 = None
        if labels_of is not None and events.get(t) is None:      # row 2392: the no-code route only for a ticket with no PR event at all
            h8, _ = nocode_route.marked_done(t, labels_of(t), donecheck_dir)
            if h8:
                sig, why = None, None
        gs = kv_ledger.field_of(got[0], "gh_state")
        row_head = gs.get("head_sha") if isinstance(gs, dict) else None
        rpr, by_pr = kv_ledger.field_of(got[0], "pr"), getattr(events, "by_pr", None)      # row 2414: the run log read carries the latest event of each PR (exit_tick.EventsByPr)
        if type(rpr) is int and by_pr and not (sig and sig["pr"] == rpr):      # the ticket's latest event is for another PR or none (2398: PR 1415 after 1413; 2390: only the closed PR 1404 is ticketed): the event of the ROW's PR stands in, when its ticket is null or this row's
            alt = by_pr.get(rpr)
            if isinstance(alt, dict) and alt.get("ticket") in (None, t, int(t) if str(t).isdigit() else t):
                sig, why = et._signal_of(alt, t)
        if sig and not (isinstance(row_head, str) and et.SHA40.match(row_head)):      # row 2180: no usable CURRENT head on the row (missing, empty, short, int, non-dict gh_state, uppercase): cannot tell, so nothing moves
            lines.append("NOT CHECKED: ticket %s: the row has no readable head (gh_state.head_sha), nothing moved" % t)
            sig, why = None, None
        elif sig and row_head != sig["head"] and type(kv_ledger.field_of(got[0], "pr")) is int and kv_ledger.field_of(got[0], "pr") == sig["pr"]:      # row 2404: the same PR was pushed again after READY_FOR_QA: the signal head is the ROW head (facts and checks are then for the row head)
            sig = dict(sig, head=row_head)
        elif sig and row_head != sig["head"]:      # row 2180: the row's CURRENT head is not the READY_FOR_QA event's head
            lines.append("NOT CHECKED: ticket %s: the row's head %s is not the READY_FOR_QA head %s, nothing moved" % (t, row_head[:8], sig["head"][:8]))
            sig, why = None, None
        tickets[t] = {"stage": exit_driver.STAGE, "ready_for_qa": sig, "builder": b if isinstance(b, str) and b.strip() else None}
        if h8:
            tickets[t]["no_code"] = True
        revs[t] = got[1]
        if why:
            lines.append("NOT CHECKED: ticket %s: %s" % (t, why))
    return tickets, revs, lines


def kv_nocode_moves(kvl, tickets, revs, apply=False):
    """Row 2392: the 2 -> 3 move of every ticket kv_tickets marked `no_code`: first the row field no_code true (nocode_route.set_no_code, one same-stage guard write, because kv_ledger.MOVE_FIELDS has no no_code and the guard refuses to set it at stage 4+), then ONE kvl.move at the revision that write left, the QA server set on the row as in kv_writer. Dry unless apply is exactly True.
    -> ([{ticket, head8, applied}], [NOT CHECKED lines]). A ticket without `no_code` is never touched; a refusal (NotChecked, Refused, a failed write) is a NOT CHECKED line and the ticket stays at stage 2."""
    moves, nc = [], []
    for t in sorted((t for t, v in tickets.items() if isinstance(v, dict) and v.get("no_code")), key=lambda x: (len(str(x)), str(x))):
        h8 = nocode_route.MARK
        rev, lines = nocode_route.set_no_code(kvl, t, apply=apply is True)
        if lines:
            nc.extend(lines)
            continue
        if rev is None:
            nc.append("NOT CHECKED: ticket %s: no revision after the no_code write, nothing moved" % t)
            continue
        try:
            got = kvl.move(t, "3", cmd=KV_CMD, reason="NO_CODE_DONECHECK", apply=apply is True, if_rev=rev if apply is True else revs.get(t), fields={"qa_assignee": QA_ASSIGNEE})
        except (kv_ledger.NotChecked, kv_ledger.Refused) as e:
            msg = str(e)
            nc.append(msg if msg.startswith(("NOT CHECKED", "REFUSED")) else "NOT CHECKED: ticket %s: %s" % (t, msg))
            continue
        if apply is True and not got.get("applied"):
            nc.append("NOT CHECKED: ticket %s: %s" % (t, KV_NO_MOVE))
            continue
        moves.append({"ticket": t, "head8": h8, "applied": bool(got.get("applied"))})
    return moves, nc


def main_kv(a, out):
    """--kv: the stage 2 tickets and builders from the live KV, the signal from the run log; see the module doc"""
    if a.db or a.tickets or not a.runlog:
        out(et.REFUSED_KV_FLAGS)
        return 2
    if a.apply and not (a.outbox and a.done):
        out(et.REFUSED_KV_APPLY)
        out(et.NO_COUNTS)
        return 2
    try:
        events = et._runlog_events(a.runlog)
        done = et._pairs(et._load(a.done)) if a.done and os.path.lexists(a.done) else set()
    except (OSError, ValueError, RecursionError) as e:
        out("NOT CHECKED: run log or done file not read (%s: %s), nothing driven" % (type(e).__name__, e))
        out(et.NO_COUNTS)
        return 2
    facts, rc = {}, 0
    try:
        facts = et._load(a.facts) if a.facts else {}
        if not isinstance(facts, dict):
            raise ValueError("the facts file must hold a json object")
    except (OSError, ValueError, RecursionError) as e:
        out("NOT CHECKED: facts file not read (%s: %s), no ticket can be checked" % (type(e).__name__, e))
        facts, rc = {}, 2
    kvl = (kv_write_open.open_for_write if a.apply else kv_ledger.cli_open)(KV_BY)      # row 2361: --apply moves stages: the Dum-E stage_sender
    if kvl is None:
        out(et.NO_COUNTS)
        return 2
    labels_of = None
    if getattr(a, "labels", None):      # row 2392: the issue labels come from a json file {ticket: [names]}; a bad file is NOT CHECKED, nothing driven
        try:
            labels = et._load(a.labels)
            if not isinstance(labels, dict):
                raise ValueError("the labels file must hold a json object")
        except (OSError, ValueError, RecursionError) as e:
            out("NOT CHECKED: labels file not read (%s: %s), nothing driven" % (type(e).__name__, e))
            out(et.NO_COUNTS)
            kvl.close()
            return 2
        labels_of = lambda t: labels.get(str(t))      # noqa: E731
    con = None
    try:
        try:
            tickets, revs, lines = kv_tickets(kvl, events, labels_of=labels_of, donecheck_dir=getattr(a, "donechecks", None) or nocode_route.DEFAULT_DIR)
        except kv_ledger.NotChecked as e:
            out(str(e)[:300])
            out(et.NO_COUNTS)
            return 2
        except Exception as e:      # noqa: BLE001
            out("NOT CHECKED: KV not read (%s)" % type(e).__name__)
            out(et.NO_COUNTS)
            return 2
        tickets, facts, bad = et._signal_matches(tickets, facts)
        writer = None
        if a.apply:
            try:
                con = notifier.open_outbox(a.outbox)
            except Exception as e:      # noqa: BLE001  (sqlite3.Error or OSError)
                out("NOT CHECKED: outbox file not opened (%s), nothing written" % type(e).__name__)
                out(et.NO_COUNTS)
                return 2
            writer = kv_writer(kvl, revs, et.outbox_job_writer(con, int(time.time())))
            out("exit_tick writer=" + KV_WRITER_NAME)
        moves, nc_lines = kv_nocode_moves(kvl, tickets, revs, apply=a.apply)      # row 2392: no tickets marked = no moves, no output
        for m in moves:
            out("%s: ticket %s no-code 2 -> 3 on APPROVE-DONECHECK %s" % ("moved" if m["applied"] else "would move", m["ticket"], m["head8"]))
        lines = lines + nc_lines
        rep = et.drive(tickets, lambda t: facts.get(t), apply=a.apply, writer=writer, done=done)
        return et._report(rep, bad, lines, a, done, out, rc)
    finally:
        if con is not None:
            con.close()
        kvl.close()
