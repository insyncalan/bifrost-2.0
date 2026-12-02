#!/usr/bin/env python3
"""Row 1884, piece d: the tower call site of the ready fixer. ONE sweep of ready_driver.drive over the tickets at engine stage 0-1, for the tower cron.

    python3 tools/ready_fix_tick.py --kv [--state FILE] --requester ID (needed by --apply) [--outbox FILE] [--wait SECONDS] [--apply] [--json]      (tower python: ~/wo/venv/bin/python)

Store: the live KV only. ITEMS (the ticket rows: stage, owner, ready_hash) and ISSUEBODY (Dum-E's copy of each issue: body and comments; the fixer's history.* and wrote.* keys) are opened through kv_ledger (open_live / open_issuebody; tower modules in env BIFROST_WO, default ~/wo). --kv is required; --db is REFUSED (exit 2, nothing opened).
DRY is the default: live=False, nothing is written, nothing is sent to Dum-E or to anyone. The bodies are the ISSUEBODY copies as they are stored (no issue.get is asked); the report says what drive would do.
--apply (needs --state and --requester, no default: the edits and messages go out under that id): live=True. Each ticket is read fresh as Dum-E `issue.get` (repo plan, target the ticket). The real consumer POPS `_data` from the reply and stores the issue in ISSUEBODY (key = ticket: body, comments, body_sha = sha1 of the body, fetched_at; NO request id), so the reply is read for its `rows[0]` (row, comments, body_sha[:12]) and the stored doc counts ONLY IF its body hashes to that body_sha, its comment count equals the reply's and its fetched_at is not before this request was sent: the strictest rule the store allows (a time window alone is never enough; an older copy never counts); a reply that carries `_data` (older Dum-E) is read directly; anything else = None = NOT CHECKED, nothing edited. The requester is --requester (also the --from of the wo.py sender). The fixer is ready_fix_live.Live with those handles, its call is
ready_driver.drive(tickets, now, live=True, send=send, move=move, open_jobs=(), fix=live.fix). Live(notify=notify): the escalation note goes to each of notifier.ESCALATE_TO through notifier.escalate_ready_fix (con, sender, now bound in a closure, row 1884 AP7, PR 656). send(job) (kill switch off, or a ticket the fixer does not take) = the job to the owner of the row through bifrost.notifier.notify (outbox file --outbox) with the wo.py sender of engine/tower/daily_cut.alert_jarvis; move is NOT wired (raises: NOT CHECKED, the move is listed, not made).
KILL SWITCH: ready_fix_live.live_enabled(): env BIFROST_READY_FIX_LIVE = 0 / off / false / no / stop turns the fix off (drive then only sends the one job to the owner as before). The summary line says fix=on|off.
--state: json {"state": {ticket: store}} = Live.state, read before the sweep (missing = empty, unreadable = exit 2) and saved atomically after every --apply sweep, so the escalation stays once per body across runs.
Board facts per ticket: lint verdict and REVIEW stamp come from the tower ticket_lint (gates/ticket_lint.py in BIFROST_WO: lint rules except L8 -> pass, review_status -> stamp); not importable = no verdict = drive says NOT CHECKED. The row's `owner` is the owner of the job (NOT CHECKED that it is the right one). stored_hash = the row's ready_hash.
Exit 0 ran and nothing NOT CHECKED, 1 something is NOT CHECKED or a fix was not written, 2 usage / state unreadable / KV or Dum-E not reachable / crash. NOT CHECKED here: the live KV, Dum-E and wo.py (tests use fakes)."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger, notifier, poller, ready_driver, ready_fix_live, review_stamp  # noqa: E402

DRY_REQUESTER = "dry-run"      # the placeholder of a dry run: nothing is sent under it
STORE_SLACK = 1      # fetched_at is whole seconds
BY = "ready-fix-tick"
REPO = "plan"
GET_OP = "issue.get"
STAGES = (0, 1)
OK = ("done", "noop")


class NotWired(RuntimeError):
    pass


def not_wired_move(ticket):
    raise NotWired("NOT CHECKED: the move to Ready is not wired in this tool (%s)" % ticket)


def wo_dir():
    return os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo")


def _doc_in(res, ticket):
    """The issue document inside an issue.get reply (_data[ticket], at the top or under detail), or None."""
    for box in (res, res.get("detail") if isinstance(res.get("detail"), dict) else None):
        data = box.get("_data") if isinstance(box, dict) else None
        d = data.get(str(ticket)) if isinstance(data, dict) else None
        if isinstance(d, dict) and isinstance(d.get("body"), str):
            return d
    return None


def _row_in(res, ticket):
    """The summary row of the issue in an issue.get reply (detail.rows or rows): {row, comments, body_sha}, or None."""
    for box in (res.get("detail") if isinstance(res.get("detail"), dict) else None, res):
        rows = box.get("rows") if isinstance(box, dict) else None
        for r in rows if isinstance(rows, list) else ():
            if isinstance(r, dict) and str(r.get("row")) == str(ticket) and isinstance(r.get("body_sha"), str) and r["body_sha"] and isinstance(r.get("comments"), int):
                return r
    return None


class Reader:
    """The current issue as Dum-E issue.get. doc(ticket) -> the document dict (body, comments) or None; fresh_body(ticket) -> the body text or None. Never raises. Every call has its own request key (a repeat of a key would be answered with the old result)."""

    def __init__(self, send, hist, requester, wait=90, clock=time.time):
        self.send, self.hist, self.requester, self.wait, self.clock = send, hist, requester, wait, clock
        self.run, self.n = int(clock() * 1000), 0

    def doc(self, ticket):
        try:
            started = self.clock()
            self.n += 1
            key = poller.dume_key("ready-fix-get", ticket, self.run, self.n)
            res = self.send(GET_OP, REPO, str(ticket), {}, self.requester, key, "ready fix: read the current body", wait=self.wait)
            if not isinstance(res, dict) or res.get("status") not in OK:
                return None
            d = _doc_in(res, ticket)
            if d is not None:
                return d
            row = _row_in(res, ticket)
            got = self.hist.get(str(ticket)) if row else None
            d = got[0] if got else None
            at = d.get("fetched_at") if isinstance(d, dict) else None
            if (isinstance(d, dict) and isinstance(d.get("body"), str) and isinstance(d.get("comments"), list)
                    and hashlib.sha1(d["body"].encode("utf-8")).hexdigest()[:12] == row["body_sha"]
                    and len(d["comments"]) == row.get("comments")
                    and isinstance(at, (int, float)) and not isinstance(at, bool) and at >= started - STORE_SLACK):
                return d
            return None
        except Exception:
            return None

    def fresh_body(self, ticket):
        d = self.doc(ticket)
        return d["body"] if d else None


def tower_board_of(wo=None):
    """-> board_of(doc) built on the tower ticket_lint, or None when it cannot be imported. verdict = {"pass": every lint rule but L8 ok, "codes": [], "stamp": current|stale|none}."""
    gates = os.path.join(wo or wo_dir(), "gates")
    if not os.path.isfile(os.path.join(gates, "ticket_lint.py")):
        return None
    if gates not in sys.path:
        sys.path.insert(0, gates)
    try:
        import ticket_lint as tl
    except Exception:
        return None

    def board_of(doc):
        body = doc.get("body") or ""
        comments = [c.get("body") or "" for c in doc.get("comments", []) if isinstance(c, dict)]
        res = tl.lint(body, comments, tl.load_words(None))
        st = tl.review_status(body, comments)[0]
        return {"pass": all(ok for rule, ok, _m in res if rule != "L8"), "codes": [], "stamp": {"CURRENT": "current", "NONE": "none"}.get(st, "stale")}
    return board_of


def gather(rows, getdoc, board_of):
    """PURE over its inputs. rows = {ticket: KV row}; getdoc(ticket) -> doc dict | None. -> ({ticket: drive ticket dict}, [NOT CHECKED line]). Only engine stage 0-1 rows; a row outside the stage rules, a body not read or a board lint that cannot run is NOT CHECKED, never a pass."""
    tickets, nc = {}, []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        try:
            st = kv_ledger.row_engine_stage(rows[t], t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % str(e).replace("NOT CHECKED: ", "", 1))
            continue
        if st not in STAGES:
            continue
        doc = getdoc(t)
        if not (isinstance(doc, dict) and isinstance(doc.get("body"), str)):
            nc.append("NOT CHECKED: ticket %s: the body was not read" % t)
            continue
        verdict = None
        if board_of is not None:
            try:
                verdict = board_of(doc)
            except Exception as e:
                nc.append("NOT CHECKED: ticket %s: the board lint failed (%s)" % (t, type(e).__name__))
        owner = rows[t].get("owner")
        tickets[str(t)] = {"stage": st, "body": doc["body"], "lead": owner if isinstance(owner, str) else None, "lint": verdict, "stored_hash": rows[t].get("ready_hash") or None, "created": None}
    return tickets, nc


def load_state(path):
    """-> (state dict, None) or (None, reason). A missing file is empty."""
    if not path or not os.path.isfile(path):
        return {}, None
    try:
        with open(path) as f:
            d = json.load(f)
        s = d.get("state") if isinstance(d, dict) else None
        if not isinstance(s, dict):
            raise ValueError("shape")
        return s, None
    except (OSError, ValueError):
        return None, "the state file is not readable"


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"state": state}, f, sort_keys=True)
    os.replace(tmp, path)


def wo_sender(requester, runner=None):
    """The sender of daily_cut.alert_jarvis: wo.py send, --from = the requester. A non-zero return OR the text NOT SENT in what it prints raises (wo.py prints `NOT SENT: ...` on its refusals), so the notifier keeps the note pending and tries again. NOT CHECKED: this box's ~/wo/wo.py has no `send` subcommand and ~/wo/pipeline/wo.py is not there."""
    wo = os.path.join(wo_dir(), "pipeline", "wo.py")
    run = runner or subprocess.run

    def sender(to, text, key):
        if runner is None and not os.path.exists(wo):
            raise RuntimeError("wo.py missing")
        r = run(["python3", wo, "send", "--from", requester, "--lead", to.lower(), "--no-gh", text[:900]], cwd=os.path.dirname(wo), capture_output=True, timeout=60)
        seen = (getattr(r, "stdout", b"") or b"") + (getattr(r, "stderr", b"") or b"")
        if isinstance(seen, bytes):
            seen = seen.decode("utf-8", "replace")
        if r.returncode != 0 or "NOT SENT" in seen:
            raise RuntimeError("send failed: rc %s%s" % (r.returncode, ", NOT SENT" if "NOT SENT" in seen else ""))
    return sender


def job_sender(outbox_path, sender, now):
    """send(job): the one job to the owner through notifier.notify (one note, one message per ticket and Dubai day). Raises when it was not sent (drive then lists it NOT CHECKED)."""
    def send(job):
        os.makedirs(os.path.dirname(os.path.abspath(outbox_path)), exist_ok=True)
        con = notifier.open_outbox(outbox_path)
        try:
            reason = "make it compliant: %s%s" % (", ".join(job.get("reasons") or []), ("; " + job["note"]) if job.get("note") else "")
            r = notifier.notify(con, {"ticket": job["ticket"], "reason": reason, "lead": job["lead"]}, int(now()), sender, deadline="before the next sweep", key="make-it-compliant-%s" % job["ticket"])
        finally:
            con.close()
        if r.get("status") not in ("sent", "duplicate"):
            raise RuntimeError("the job was not sent: %s" % r.get("status"))
    return send


def make_notify(outbox_path, sender, now):
    """Binds the notifier outbox connection, the sender and the clock into notify(ticket, text) for Live(notify=...) (row 1884 AP7, notifier.escalate_ready_fix): the same text to each of notifier.ESCALATE_TO, once per ticket, text and Dubai day. -> the notifier's result dict; a failing sender leaves that recipient pending (Live counts it as not escalated and tries again next sweep). Never raises on a send."""
    def notify(ticket, text):
        os.makedirs(os.path.dirname(os.path.abspath(outbox_path)), exist_ok=True)
        con = notifier.open_outbox(outbox_path)
        try:
            return notifier.escalate_ready_fix(con, ticket, text, int(now()), sender)
        finally:
            con.close()
    return notify


def sweep(items, hist, dume, a, now, state, sender, board_of, clock=time.time, out=print):
    """One sweep. -> (report, nc lines, Live or None). items / hist = KVLedger-like handles, dume = send callable, a = parsed args."""
    rows = items.rows()
    nc = list(items.failed_lines())
    if not a.apply:
        def stored(t):
            got = hist.get(str(t))
            return got[0] if got else None
        tickets, more = gather(rows, stored, board_of)
        return ready_driver.drive(tickets, now(), live=False, open_jobs=()), nc + more, None
    reader = Reader(dume, hist, a.requester, a.wait, clock)
    tickets, more = gather(rows, reader.doc, board_of)
    notify = make_notify(a.outbox, sender, now)
    live = ready_fix_live.Live(dume, hist, items, BY, now, state=state, requester=a.requester, wait=a.wait, fresh_body=reader.fresh_body, notify=notify)
    live.ad = review_stamp.StampAdapters(dume, hist, items, BY, now, a.requester, a.wait, reader.fresh_body, notify=notify, doc_of=reader.doc, board_of=board_of)      # the restamp also writes the board REVIEW stamp (PM ruling 01-12)
    rep = ready_driver.drive(tickets, now(), live=True, send=job_sender(a.outbox, sender, now), move=not_wired_move, open_jobs=(), fix=live.fix)
    return rep, nc + more, live


def lines_of(rep, applied):
    ls = []
    for f in rep["fixes"]:
        ls.append("fix %s: %s (state %s, tries %s)%s" % (f["ticket"], f["outcome"], f["state"], f["tries"], (" " + "; ".join(f["notes"])) if f["notes"] else ""))
    for j in rep["jobs"]:
        ls.append("%s %s: job %s to %s (%s)" % ("job" if applied else "WOULD job", j["ticket"], j["kind"], j["lead"], ",".join(j["reasons"])))
    for t in rep["moves"]:
        ls.append("%s %s: move to Ready" % ("move" if applied else "WOULD move", t))
    for t in rep["held"]:
        ls.append("held %s: a job is already open" % t)
    for t in rep["later"]:
        ls.append("later %s: made after this sweep started" % t)
    for n in rep["not_checked"]:
        ls.append("not_checked: %s %s" % (n.get("ticket"), n.get("why")))
    return ls


def bad_fixes(rep):
    return [f for f in rep["fixes"] if f.get("state") in ("not_checked", "refused")]


def main(argv=None, out=print, opener=None, dume_loader=None, sender=None, now=None, board_of="tower", clock=time.time):
    ap = argparse.ArgumentParser(description="Row 1884 piece d: one ready-fix sweep (dry by default)")
    ap.add_argument("--kv", action="store_true", help="the live KV (ITEMS and ISSUEBODY); the only store")
    ap.add_argument("--db", help="REFUSED with --kv")
    ap.add_argument("--state", help="json file of Live.state, kept between sweeps (needed by --apply)")
    ap.add_argument("--requester", help="the id the edits and messages go out under; REQUIRED by --apply, no default")
    ap.add_argument("--outbox", help="notifier outbox file (default: next to --state)")
    ap.add_argument("--wait", type=int, default=90)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv:
        ap.error("--kv is required (the live KV is the only store)")
    if a.apply and not a.state:
        ap.error("--apply needs --state")
    if a.apply and not (a.requester and a.requester.strip()):
        ap.error("--apply needs --requester (no default)")
    a.requester = a.requester or DRY_REQUESTER
    a.outbox = a.outbox or (a.state + ".outbox.db" if a.state else None)
    now = now or (lambda: int(time.time()))
    state, why = load_state(a.state)
    if state is None:
        out("ready_fix_tick not_checked (%s)" % why)
        return 2
    if a.apply:
        try:
            dume = (dume_loader or load_dume)()
        except kv_ledger.NotChecked as e:
            out(str(e))
            return 2
    else:
        dume = None
    if board_of == "tower":
        board_of = tower_board_of()
    handles = None
    live = None
    try:
        try:
            handles = (opener or open_kv)()
        except kv_ledger.NotChecked as e:
            out(str(e))
            return 2
        items, hist = handles
        rep, nc, live = sweep(items, hist, dume, a, now, state, sender or wo_sender(a.requester), board_of, clock, out)
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    except Exception as e:      # noqa: BLE001  (a crash is not_checked, never "no change")
        out("ready_fix_tick not_checked (crash: %s)" % type(e).__name__)
        return 2
    finally:
        if a.apply and a.state:
            try:
                save_state(a.state, live.state if live is not None else state)
            except OSError:
                out("NOT CHECKED: the state file was not saved")
        for h in (handles or ()):
            try:
                h.close()
            except Exception:      # noqa: BLE001
                pass
    if a.json:
        out(json.dumps(rep, sort_keys=True, default=list))
    for x in nc:
        out(x)
    for x in lines_of(rep, a.apply):
        out(x)
    on = ready_fix_live.live_enabled()
    out("ready_fix_tick %s fix=%s jobs=%d moves=%d fixes=%d writes=%d held=%d not_checked=%d kv_not_checked=%d" % (
        "applied" if a.apply else "dry-run", "on" if on else "off", len(rep["jobs"]), len(rep["moves"]), len(rep["fixes"]), rep["writes"], len(rep["held"]), len(rep["not_checked"]), len(nc)))
    return 1 if (nc or rep["not_checked"] or bad_fixes(rep)) else 0


def open_kv():
    """-> (ITEMS handle, ISSUEBODY handle) of the live KV through kv_ledger; NotChecked when either cannot be reached."""
    items = kv_ledger.open_live(by=BY)
    try:
        return items, kv_ledger.open_issuebody(by=BY)
    except Exception:
        items.close()
        raise


def load_dume():
    """The tower dume client (engine/tower/dume_client.send); NotChecked when the tower's dume_cli.py is not on this box."""
    if not os.path.isfile(os.path.join(wo_dir(), "dume_cli.py")):
        raise kv_ledger.NotChecked("NOT CHECKED: the tower dume_cli.py is not in %s: Dum-E cannot be reached" % wo_dir())
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    try:
        import dume_client
    except Exception as e:
        raise kv_ledger.NotChecked("NOT CHECKED: the tower dume client did not import (%s)" % type(e).__name__)
    return dume_client.send


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run_exit1_ok("ready_fix_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
