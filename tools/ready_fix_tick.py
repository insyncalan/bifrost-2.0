#!/usr/bin/env python3
"""Row 1884, piece d: the tower call site of the ready fixer. ONE sweep of ready_driver.drive over the tickets at engine stage 0-1, for the tower cron.

    python3 tools/ready_fix_tick.py --kv [--state FILE] --requester ID (needed by --apply) [--outbox FILE] [--wait SECONDS] [--row TICKET ...] [--board-json FILE] [--status-field ID] [--options FILE] [--apply] [--json]      (tower python: ~/wo/venv/bin/python)

Store: the live KV only. ITEMS (the ticket rows: stage, owner, ready_hash) and ISSUEBODY (Dum-E's copy of each issue: body and comments; the fixer's history.* and wrote.* keys) are opened through kv_ledger (open_live / open_issuebody; tower modules in env BIFROST_WO, default ~/wo). --kv is required; --db is REFUSED (exit 2, nothing opened).
--row TICKET (row 2317, repeatable): the sweep reads and fixes ONLY the named tickets, so a live test on one row cannot touch another; a name that is not digits is refused (exit 2, nothing opened); a named ticket the KV has no row for is NOT CHECKED. Without --row every ticket at stage 0-1 is swept as before.
DRY is the default: live=False, nothing is written, nothing is sent to Dum-E or to anyone. The bodies are the ISSUEBODY copies as they are stored (no issue.get is asked); the report says what drive would do.
--apply (needs --state and --requester, no default: the edits and messages go out under that id): live=True. Each ticket is read fresh as Dum-E `issue.get` (repo plan, target the ticket). The real consumer POPS `_data` from the reply and stores the issue in ISSUEBODY (key = ticket: body, comments, body_sha = sha1 of the body, fetched_at; NO request id), so the reply is read for its `rows[0]` (row, comments, body_sha[:12]) and the stored doc counts ONLY IF its body hashes to that body_sha, its comment count equals the reply's and its fetched_at is not before this request was sent: the strictest rule the store allows (a time window alone is never enough; an older copy never counts); a reply that carries `_data` (older Dum-E) is read directly; anything else = None = NOT CHECKED, nothing edited. The requester is --requester (also the --from of the wo.py sender). The fixer is ready_fix_live.Live with those handles, its call is
ready_driver.drive(tickets, now, live=True, send=send, move=move, open_jobs=(), fix=live.fix). Live(notify=notify): the escalation note goes to each of notifier.ESCALATE_TO through notifier.escalate_ready_fix (con, sender, now bound in a closure, row 1884 AP7, PR 656). send(job) (kill switch off, or a ticket the fixer does not take) = the job to the owner of the row through bifrost.notifier.notify (outbox file --outbox) with the wo.py sender of engine/tower/daily_cut.alert_jarvis; the move to Ready is ONE Dum-E project.field.set per ticket (row 1969): the card's Status = the option id of \"1 Ready for Build\"; needs --board-json, --status-field and --options (no hard-coded id), else the move is NOT CHECKED, listed, not made. Under --apply only; dry lists it.
KILL SWITCH: ready_fix_live.live_enabled(): env BIFROST_READY_FIX_LIVE = 0 / off / false / no / stop turns the fix off (drive then only sends the one job to the owner as before). The summary line says fix=on|off.
--state: json {"state": {ticket: store}} = Live.state, read before the sweep (missing = empty, unreadable = exit 2) and saved atomically after every --apply sweep, so the escalation stays once per body across runs.
Board facts per ticket: lint verdict and REVIEW stamp come from the tower ticket_lint (gates/ticket_lint.py in BIFROST_WO: lint rules except L8 -> pass, review_status -> stamp); not importable = no verdict = drive says NOT CHECKED. The row's `owner` is the owner of the job (NOT CHECKED that it is the right one). stored_hash = the row's ready_hash.
Row 2349 (replaces the 2340 order): the move to Ready is three writes, in this order, the KV row being the truth and the board its mirror: (1) the row's ready_hash = ready.five_items_hash of the body the sweep judged (the existing ready_fix_live restamp writer, a row that already has one is not rewritten), (2) the KV stage 0 -> 1 (kvl.move through the Dum-E stage_sender, ledger.correct, compare-and-set), (3) the board card (Dum-E project.field.set). The board inputs are checked before any write. A failure of (1) or (2) sends no board op (NOT CHECKED, exit 2, the row stays at stage 0); a failure of (3) leaves the KV at stage 1 with no rollback (NOT CHECKED naming the board card, exit 2). Dry: none.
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
from bifrost import board_writer, drift, held_row, kv_ledger, kv_pickup_plan, notifier, poller, ready, ready_driver, ready_fix_live, review_stamp  # noqa: E402
sys.path.insert(0, HERE)
import board_apply  # noqa: E402
import shadow_daily  # noqa: E402

DRY_REQUESTER = "dry-run"      # the placeholder of a dry run: nothing is sent under it
STORE_SLACK = 1      # fetched_at is whole seconds
BY = "ready-fix-tick"
REPO = "plan"
GET_OP = "issue.get"
STAGES = (0, 1)
OK = ("done", "noop")
MOVE_OP = "project.field.set"
READY_STATUS = drift.STATUS["1"]      # "1 Ready for Build"


class NotWired(RuntimeError):
    pass


class NoTeam(NotWired):
    """Row 2369: no owner and no usable card Team: NOT CHECKED for that ticket (exit 1), not a failed KV write (exit 2)."""


OWNER_CMD = "ready_fix.owner"
NO_TEAM = "NOT CHECKED: ticket %s has no owner and no usable board Team (%s): no owner written, not moved to Ready"


def owner_plan(row, team, ticket):
    """PURE. Row 2369: what the move to Ready does about the row's owner. -> ("keep", None) the row has an owner (a person's owner always wins, whatever the Team says); ("set", name) no owner and the card Team is one roster name (name = the lower-case roster name); ("nc", text) no owner and no usable Team (no card, empty, not one roster name): the NOT CHECKED line."""
    cur = row.get("owner") if isinstance(row, dict) else None
    if cur is not None and not (isinstance(cur, str) and not cur.strip()):
        return "keep", None
    why = team_problem(team)
    if why:
        return "nc", NO_TEAM % (ticket, why)
    return "set", kv_pickup_plan.roster_name(team)


def team_problem(team):
    """PURE. Why the card Team cannot be the owner, or None when it is one roster name."""
    if team is None:
        return "no Team on the card"
    if not isinstance(team, str) or not team.strip():
        return "Team is empty"
    if not kv_pickup_plan.on_roster(team):
        return "Team is not one roster name"
    return None


def write_owner(kvl, ticket, got, name):
    """Row 2369: ONE compare-and-set write of the row with `owner` = name, on the revision read (kvl.write_row = guard.write mode update, last=rev): a person's write in between makes it fail. True only when written."""
    try:
        kvl.write_row(str(ticket), dict(got[0], owner=name), got[1], got[0], OWNER_CMD, "ready fix: owner from the board card Team", by=BY)
    except Exception:      # noqa: BLE001  (the row changed since the read, or the guard refused: nothing after it is written)
        return False
    return True


NO_TEAM_1 = "NOT CHECKED: ticket %s is at stage 1 with no owner and no usable board Team (%s): no owner written"


def backfill_owners(rows, teams, kvl, apply):
    """Row 2390: a row already at engine stage 1 with no owner gets the owner from the card Team, the same owner_plan and the same one compare-and-set write as the move to Ready (which a stage-1 row never reaches again). Stage 0 is the move's own step, other stages and held rows are not touched, a row that has an owner is never changed.
    -> (lines, not_checked, written): dry says `WOULD set owner T: name`, apply re-reads the row, writes once and says `owner T: name (stage 1, the card Team)`; no usable Team is one NOT CHECKED line and no write."""
    lines, nc, written = [], [], []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        row = rows[t]
        try:
            if not isinstance(row, dict) or kv_ledger.row_engine_stage(row, t)[0] != 1 or held_row.reading(row)[0] != "free":
                continue
        except kv_ledger.NotChecked:
            continue      # gather says it
        kind, val = owner_plan(row, teams.get(str(t)), t)
        if kind == "keep":
            continue
        if kind == "nc":
            nc.append(NO_TEAM_1 % (t, team_problem(teams.get(str(t)))))
            continue
        if not apply:
            lines.append("WOULD set owner %s: %s (stage 1, the card Team)" % (t, val))
            continue
        try:
            got = kvl.get(str(t))
            fresh = got is not None and kv_ledger.row_engine_stage(got[0], str(t))[0] == 1 and owner_plan(got[0], teams.get(str(t)), t)[0] == "set"
        except Exception:      # noqa: BLE001
            got, fresh = None, False
        if got is None:
            nc.append("NOT CHECKED: ticket %s: the row could not be read again, no owner written" % t)
        elif fresh and not write_owner(kvl, t, got, val):
            nc.append("NOT CHECKED: ticket %s: the owner %s was not written (the row changed or the write was refused)" % (t, val))
        elif fresh:
            lines.append("owner %s: %s (stage 1, the card Team)" % (t, val))
            written.append(str(t))
    return lines, nc, written


def not_wired_move(ticket):
    raise NotWired("NOT CHECKED: the move to Ready is not wired in this tool (%s)" % ticket)


def make_move(dume, a, load_json=None, kvl=None, kv_failed=None, hash_write=None, clock=None):
    """-> move(ticket) for ready_driver.drive: ONE Dum-E project.field.set (the board Status of the ticket's card = the "1 Ready for Build" option id), key = dume_key("ready-move", ticket, <KV revision read after the stage 1 write; no KV: the sweep's start second>) (row 2355: a later move of the same ticket is a new request, a retry of the same move keeps its key); an answer whose integer ts is older than the send minus 5 s is a replayed old result and is NOT CHECKED. The board items file (--board-json), the Status field id (--status-field) and the options file (--options, {"status": {text: option id}}) are read on the FIRST move only; any of them missing, a ticket with no card or no option id, or a reply that is not done / noop raises (drive lists it NOT CHECKED, never a counted move)."""
    load = load_json or shadow_daily.load_json
    cache = {}

    def inputs():
        if "v" not in cache:
            if a.status_field is None or not a.board_json or not a.options:
                raise NotWired("REFUSED: the move to Ready needs --status-field and --options (the option id of %r), as tools/board_tick.py; nothing sent, NOT CHECKED" % READY_STATUS)
            items = load(a.board_json) if os.path.isfile(a.board_json) else None
            opts = load(a.options) if os.path.isfile(a.options) else None
            opt = opts.get("status", {}).get(READY_STATUS) if isinstance(opts, dict) and isinstance(opts.get("status"), dict) else None
            if not isinstance(items, list) or not opt:
                raise NotWired("NOT CHECKED: the move to Ready: the board items file or the option id of %r is not readable (nothing sent)" % READY_STATUS)
            cache["v"] = (board_apply.item_ids(items), opt)
            cache["teams"] = board_apply.item_teams(items)      # row 2369: the card Team, read only
        return cache["v"]

    owner_write = lambda ticket, got, name: write_owner(kvl, ticket, got, name)      # row 2390: the writer is module level, the backfill uses it too

    def kv_first(ticket):
        """Row 2349: the KV row is the truth, so it is written FIRST: (1) the row's ready_hash (hash_write, the existing ready_fix_live restamp writer), (2) the stage 0 -> 1 (kv_move). A failure of either is NOT CHECKED and nothing after it is sent (no board op)."""
        try:
            got = kvl.get(str(ticket))
            if got is None:
                raise NotWired("NOT CHECKED: ticket %s has no KV row, nothing written" % ticket)
            if kv_ledger.row_engine_stage(got[0], str(ticket))[0] != 0:      # no longer at stage 0 since the sweep read it (already 1, or further on): nothing is written, no move back
                return False
            kind, val = owner_plan(got[0], cache.get("teams", {}).get(str(ticket)), ticket)      # row 2369: the owner comes FIRST: owner, ready_hash, stage
            if kind == "nc":
                raise NoTeam(val)
            if kind == "set" and not owner_write(ticket, got, val):
                raise NotWired("NOT CHECKED: ticket %s: the owner %s was not written (the row changed or the write was refused), nothing after it written or sent" % (ticket, val))
            if callable(hash_write) and not (isinstance(got[0].get("ready_hash"), str) and got[0]["ready_hash"].strip()):
                if hash_write(str(ticket)) is not True:
                    raise NotWired("NOT CHECKED: ticket %s: the ready_hash was not written, no stage and no board op sent" % ticket)
            if kv_move(kvl, ticket) is not True:      # the row is no longer at stage 0 (moved on, or found so at the retry): no board op, the board is never set from a row the ledger did not take to 1
                return False
        except NoTeam:
            raise      # row 2369: NOT CHECKED, nothing written, not a failed KV write
        except (NotWired, kv_ledger.NotChecked, kv_ledger.Refused, kv_ledger.QueueUnreachable):
            if kv_failed is not None:
                kv_failed.append(str(ticket))      # main: exit 2 (ticket 2340 AP3, a failed or refused KV write)
            raise
        return True

    clock = clock or time.time      # looked up at the call, so a test may stand in for time.time
    started = int(clock())      # row 2355: the sweep's start second, the key's part when there is no KV handle

    def rev_after(ticket):
        """Row 2355: the revision of the KV row read AFTER kv_first took it to stage 1. A failed or empty read is NOT CHECKED and nothing is sent."""
        try:
            got = kvl.get(str(ticket))
        except Exception as e:      # noqa: BLE001
            got = None
            why = type(e).__name__
        else:
            why = "no row"
        if not got or not isinstance(got[1], int) or isinstance(got[1], bool):
            if kv_failed is not None:
                kv_failed.append(str(ticket))
            raise NotWired("NOT CHECKED: ticket %s: the KV revision after the stage 1 write could not be read (%s), no board op sent" % (ticket, why))
        return got[1]

    def move(ticket):
        ids, opt = inputs()      # the board inputs are checked BEFORE any write: a missing card or option writes nothing at all
        item = ids.get(str(ticket))
        if not board_writer.valid_item_id(item):
            raise NotWired("NOT CHECKED: ticket %s has no card on the board items file (no move)" % ticket)
        token = started
        if kvl is not None:
            if not kv_first(ticket):
                return
            token = rev_after(ticket)
        key = poller.dume_key("ready-move", ticket, token)      # row 2355: a new move of the same ticket is a new request (the KV revision after the stage 1 write; no KV: the sweep's start second); a retry of the same move keeps its key
        try:
            sent = clock()
            res = dume(MOVE_OP, REPO, "0", board_writer.payload(item, a.status_field, opt), a.requester, key, "ready fix: move to Ready", wait=a.wait)
            ok = isinstance(res, dict) and res.get("status") in OK
            why = None if ok else "Dum-E did not take the move (%s)" % (res.get("status") if isinstance(res, dict) else "no reply")
            if ok and is_replay(res, sent):
                why = "NOT CHECKED: Dum-E answered %s with a result from %s, older than this send at %s: a replayed answer, the move is not counted" % (res.get("status"), res.get("ts"), int(sent))
        except Exception as e:      # noqa: BLE001  (a crash of the board op is NOT CHECKED, the KV row stays where it is)
            why = "%s: %s" % (type(e).__name__, e)
        if why:
            if kvl is not None and kv_failed is not None:
                kv_failed.append(str(ticket))      # row 2349 AP4: the KV is at stage 1 and the board card is not: exit 2
            raise RuntimeError("%s%s" % (why, ": the KV row is at stage 1, the board card %s is not on Ready (no rollback)" % item if kvl is not None else ""))
    return move


REPLAY_SLACK = 5      # seconds: a result stamped more than this before the send is the queue's old answer to a repeated key (row 2355)


def is_replay(res, sent):
    """PURE. Row 2355: True when the answer carries an integer ts older than the moment of the send minus REPLAY_SLACK. No ts (a fake, an older client) is not a replay."""
    ts = res.get("ts") if isinstance(res, dict) else None
    return isinstance(ts, int) and not isinstance(ts, bool) and ts < sent - REPLAY_SLACK


KV_MOVE_CMD = "ready-fix-tick"


CHANGED_SINCE_READ = "changed since the read"      # the text of the NotChecked of KVLedger.move when if_rev is not the row's revision (kv_ledger.py), row 2353


def kv_move(kvl, ticket):
    """Row 2340: the KV half of the move to Ready, through the ledger's own path: kvl.move(ticket, "1", ...) = ONE Dum-E ledger.correct request (stage_sender), compare-and-set on the revision read now. The row's own ready_hash is on it already (the driver moves only a ticket whose stored hash matches the body); kvl.move refuses a hashless stage 1, never forced here. A row already at stage 1 is 0 writes. No handle = NOT CHECKED, never a silent skip."""
    if kvl is None:
        raise NotWired("NOT CHECKED: the KV stage write is not wired (no ITEMS handle) for ticket %s" % ticket)
    got = kvl.get(str(ticket))
    if got is None:
        raise NotWired("NOT CHECKED: ticket %s has no KV row, the stage was not written" % ticket)
    if kv_ledger.row_engine_stage(got[0], str(ticket))[0] != 0:      # a row that is no longer at stage 0 since the sweep read it (already 1, or further on) is never written (no move back)
        return False      # row 2353 review (Wanda): the row moved on, nothing written, and the caller sends NO board op
    for attempt in (1, 2):      # row 2353: ONE retry, and only for the refusal "changed since the read" (the row's revision moved between our read and our write: kv_ledger.py move); the cause of that change is not proven
        try:
            kvl.move(str(ticket), "1", cmd=KV_MOVE_CMD, reason="READY_CHECK_PASSED, move to Ready", apply=True, if_rev=got[1])
            break
        except kv_ledger.NotChecked as e:
            if attempt == 2 or type(e) is not kv_ledger.NotChecked or CHANGED_SINCE_READ not in str(e):      # QueueUnreachable and every other NotChecked are never retried; a second refusal is NOT CHECKED as before
                raise
            got = kvl.get(str(ticket))      # re-read once, check stage 0 again, no second hash write, no move back
            if got is None:
                raise NotWired("NOT CHECKED: ticket %s has no KV row, the stage was not written" % ticket)
            if kv_ledger.row_engine_stage(got[0], str(ticket))[0] != 0:
                return False      # found moved on at the re-read: no board op either
    back = kvl.get(str(ticket))      # read back: the row must now read engine stage 1
    if back is None or kv_ledger.row_engine_stage(back[0], str(ticket))[0] != 1:
        raise NotWired("NOT CHECKED: ticket %s: the KV stage read back is not 1 after the write" % ticket)
    return True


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
        self.states = {}      # 2260: ticket -> the state of the summary row of the last issue.get reply (raw value, not judged here)

    def doc(self, ticket):
        try:
            started = self.clock()
            self.n += 1
            key = poller.dume_key("ready-fix-get", ticket, self.run, self.n)
            res = self.send(GET_OP, REPO, str(ticket), {}, self.requester, key, "ready fix: read the current body", wait=self.wait)
            if not isinstance(res, dict) or res.get("status") not in OK:
                return None
            d = _doc_in(res, ticket)
            row = _row_in(res, ticket)
            self.states.pop(str(ticket), None)
            if row is not None and "state" in row:
                self.states[str(ticket)] = row["state"]
            if d is not None:
                return d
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

    def state_of(self, ticket, doc=None):
        """2260: the issue state of the last issue.get reply for the ticket (its summary row); a reply with no state in its row gives the doc's own state key (an older shape that carries _data), else None."""
        if str(ticket) in self.states:
            return self.states[str(ticket)]
        return doc.get("state") if isinstance(doc, dict) else None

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


def _short(v):
    r = repr(v)
    return r if len(r) <= 40 else r[:37] + "..."


def gather(rows, getdoc, board_of, skipped=None, state_of=None):
    """PURE over its inputs. rows = {ticket: KV row}; getdoc(ticket) -> doc dict | None. -> ({ticket: drive ticket dict}, [NOT CHECKED line]). Only engine stage 0-1 rows; a row outside the stage rules, a body not read or a board lint that cannot run is NOT CHECKED, never a pass. A stage-0 row whose KV `hold` is set is left out and its ticket appended to `skipped` (row 2140); a row that is not a dict has no readable hold: NOT CHECKED, not moved."""
    tickets, nc = {}, []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        if not isinstance(rows[t], dict):
            nc.append("NOT CHECKED: ticket %s: the row is not a dict, hold not read" % t)
            continue
        try:
            st = kv_ledger.row_engine_stage(rows[t], t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % str(e).replace("NOT CHECKED: ", "", 1))
            continue
        if st not in STAGES:
            continue
        if st == 0:
            state, why = held_row.reading(rows[t])
            if state == "held":
                if skipped is not None:
                    skipped.append(str(t))
                continue
            if state == "unreadable":
                nc.append("NOT CHECKED: ticket %s: %s, not guessed, not moved" % (t, why))
                continue
        doc = getdoc(t)
        if not (isinstance(doc, dict) and isinstance(doc.get("body"), str)):
            nc.append("NOT CHECKED: ticket %s: the body was not read" % t)
            continue
        istate = state_of(t, doc) if state_of else doc.get("state")      # 2260: the state of the issue; no new read (live: the issue.get summary row; dry: the stored copy)
        if istate not in ("open", "closed"):
            nc.append("NOT CHECKED: ticket %s: the issue state was not read (state=%s), not skipped, not judged" % (t, _short(istate)))
            continue
        verdict = None
        if board_of is not None:
            try:
                verdict = board_of(doc)
            except Exception as e:
                nc.append("NOT CHECKED: ticket %s: the board lint failed (%s)" % (t, type(e).__name__))
        owner = rows[t].get("owner")
        tickets[str(t)] = {"stage": st, "body": doc["body"], "lead": owner if isinstance(owner, str) else None, "lint": verdict, "stored_hash": rows[t].get("ready_hash") or None, "created": None, "issue_state": istate}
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
    if getattr(a, "row", None):      # row 2317: only the named tickets; one that has no KV row is said, never skipped silently
        want = {str(x) for x in a.row}
        nc += ["NOT CHECKED: ticket %s: --row named it and the KV has no row for it" % t for t in sorted(want - {str(k) for k in rows})]
        rows = {t: r for t, r in rows.items() if str(t) in want}
    teams = board_teams(a)
    back, back_nc, back_written = backfill_owners(rows, teams, items, a.apply)      # row 2390: rows already at stage 1 never reach the move, so the owner is set here
    nc += back_nc
    if not a.apply:
        def stored(t):
            got = hist.get(str(t))
            return got[0] if got else None
        skipped = []
        tickets, more = gather(rows, stored, board_of, skipped)
        rep = ready_driver.drive(tickets, now(), live=False, open_jobs=())
        rep["skipped"] = skipped
        rep["owner_plan"] = back + dry_owner_plan(rep["moves"], rows, a)
        return rep, nc + more, None
    reader = Reader(dume, hist, a.requester, a.wait, clock)
    kv_failed = []
    skipped = []
    tickets, more = gather(rows, reader.doc, board_of, skipped, reader.state_of)
    notify = make_notify(a.outbox, sender, now)
    live = ready_fix_live.Live(dume, hist, items, BY, now, state=state, requester=a.requester, wait=a.wait, fresh_body=reader.fresh_body, notify=notify)
    live.ad = review_stamp.StampAdapters(dume, hist, items, BY, now, a.requester, a.wait, reader.fresh_body, notify=notify, doc_of=reader.doc, board_of=board_of)      # the restamp also writes the board REVIEW stamp (PM ruling 01-12)
    def hash_write(t):      # row 2349: the five-items hash of the body the sweep judged, written by the existing ready_fix_live restamp writer (the plain KV compare-and-set write, not the stamp variant)
        body = tickets.get(str(t), {}).get("body")
        return isinstance(body, str) and ready_fix_live.Adapters.restamp(live.ad, str(t), ready.five_items_hash(body))
    rep = ready_driver.drive(tickets, now(), live=True, send=job_sender(a.outbox, sender, now), move=make_move(dume, a, kvl=items, kv_failed=kv_failed, hash_write=hash_write, clock=clock), open_jobs=(), fix=live.fix)
    rep["skipped"] = skipped
    rep["kv_stage_failed"] = kv_failed
    rep["owner_plan"] = back
    return rep, nc + more, live


def board_teams(a, load=None):
    """Row 2390: {ticket: card Team} from the board items file (read only); {} when it is not readable (the owner step then says NOT CHECKED per row)."""
    path = getattr(a, "board_json", None)
    try:
        items = (load or shadow_daily.load_json)(path) if path and os.path.isfile(path) else None
    except Exception:      # noqa: BLE001
        items = None
    return board_apply.item_teams(items) if isinstance(items, list) else {}


def dry_owner_plan(moves, rows, a, load=None):
    """Row 2369, dry run: for each ticket the sweep would move, the owner step as lines, nothing written: "WOULD set owner T: name", or the NOT CHECKED line (no usable Team). A row that has an owner says nothing. The board items file is read only."""
    items = None
    path = getattr(a, "board_json", None)
    try:
        if path and os.path.isfile(path):
            items = (load or shadow_daily.load_json)(path)
    except Exception:      # noqa: BLE001
        items = None
    teams = board_apply.item_teams(items) if isinstance(items, list) else {}
    ls = []
    for t in moves:
        kind, val = owner_plan(rows.get(str(t)) if isinstance(rows, dict) else None, teams.get(str(t)), t)
        if kind == "set":
            ls.append("WOULD set owner %s: %s (the card Team), before the ready_hash and the move" % (t, val))
        elif kind == "nc":
            ls.append(val)
    return ls


def lines_of(rep, applied):
    ls = []
    ls.extend(rep.get("owner_plan", ()))
    for f in rep["fixes"]:
        ls.append("fix %s: %s (state %s, tries %s)%s" % (f["ticket"], f["outcome"], f["state"], f["tries"], (" " + "; ".join(f["notes"])) if f["notes"] else ""))
    for j in rep["jobs"]:
        ls.append("%s %s: job %s to %s (%s)" % ("job" if applied else "WOULD job", j["ticket"], j["kind"], j["lead"], ",".join(j["reasons"])))
    for t in rep["moves"]:
        ls.append("%s %s: move to Ready" % ("move" if applied else "WOULD move", t))
    for t in rep["held"]:
        ls.append("held %s: a job is already open" % t)
    for t in rep.get("skipped", ()):
        ls.append("held: skipped %s (the row hold is set)" % t)
    for t in rep.get("skipped_closed", ()):
        ls.append("skipped: ticket %s, issue closed on GitHub" % t)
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
    ap.add_argument("--board-json", help="the project items list (Dum-E project.items.3); the move to Ready finds the card here (default: next to --state, items.json)")
    ap.add_argument("--status-field", type=int, help="the board Status field id (none hard-coded); needed by the move")
    ap.add_argument("--options", help='json {"status": {"1 Ready for Build": option id}} (default: next to --state, board-options.json)')
    ap.add_argument("--wait", type=int, default=90)
    ap.add_argument("--row", action="append", default=None, help="row 2317: sweep only this ticket (digits; repeat the flag for more); default every ticket at stage 0-1")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv:
        ap.error("--kv is required (the live KV is the only store)")
    for x in a.row or ():
        if not (x.isascii() and x.isdigit()):
            ap.error("--row takes a ticket number, got %r" % x[:20])
    if a.apply and not a.state:
        ap.error("--apply needs --state")
    if a.apply and not (a.requester and a.requester.strip()):
        ap.error("--apply needs --requester (no default)")
    a.requester = a.requester or DRY_REQUESTER
    sd = os.path.dirname(os.path.abspath(a.state)) if a.state else None
    a.board_json = a.board_json or (os.path.join(sd, "items.json") if sd else None)
    a.options = a.options or (os.path.join(sd, "board-options.json") if sd else None)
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
            handles = (opener or (lambda: open_kv(dume)))()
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
    out("ready_fix_tick %s fix=%s jobs=%d moves=%d fixes=%d writes=%d held=%d skipped_closed=%d not_checked=%d kv_not_checked=%d" % (
        "applied" if a.apply else "dry-run", "on" if on else "off", len(rep["jobs"]), len(rep["moves"]), len(rep["fixes"]), rep["writes"], len(rep["held"]), len(rep.get("skipped_closed", ())), len(rep["not_checked"]), len(nc)))
    if rep.get("kv_stage_failed"):      # row 2340 (ticket AP3): a failed or refused KV stage write is exit 2
        return 2
    return 1 if (nc or rep["not_checked"] or bad_fixes(rep)) else 0


def open_kv(dume=None):
    """-> (ITEMS handle, ISSUEBODY handle) of the live KV through kv_ledger; NotChecked when either cannot be reached. With dume (--apply): the ITEMS handle also carries the Dum-E stage_sender (row 2340: the stage 0 -> 1 write of the move to Ready; the one sender of build_progress_tick, no second copy)."""
    sender = None
    if dume is not None:
        import build_progress_tick      # lazy: it imports this module inside a function too
        sender = build_progress_tick.dume_stage_sender(dume)
    items = kv_ledger.open_live(by=BY, stage_sender=sender)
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
