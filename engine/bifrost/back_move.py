"""Back-moves and forward-moves: put a ticket at any stage (0, 1, 2, 3, 4, 4R, 5, 6) from any stage through the real engine events, never by editing the ledger.
The plan is the shortest chain of PR_REVERTED, QA_FAILED, BUILD_STOPPED and BODY_CHANGED rows of rules/transitions.json (the file the engine reads: BIFROST_TRANSITIONS or <repo>/rules/transitions.json)
from the ticket's current state to the target; only rows that need nothing but the event type count (no `when`, no `ctx`), so no fact is invented. No path = refused, with the reason.
Forward targets (--to 2|3|4|4R|5|6) also allow the one forward row that needs nothing but its type, MERGED (T27, from 1, 2 or 3 to 5), and need --done-check TEXT (the done-check comment id or time): that step is source "forward-move",
evidence {forward_move: <source_id>, done_check: TEXT}. A forward step whose row has a `when` or `ctx` guard (a result, a head, a pr) or is a verdict/fact row (QA_PASSED, READY_CHECK_PASSED, ...) is never emitted and nothing is invented: the move is refused (exit 1) and the guard is named with file:line.
With --bodies FILE (the same file as bifrost.seed_stage: JSON {"<ticket>": "<issue body>"}, the stored body of each ticket) a ticket at stage 0 may also take T03 READY_CHECK_PASSED (0 to 1), the one verdict row this tool emits: the event is
bifrost.ready.ready_passed_event(body), the same call seed_stage makes, so its body_hash is the five-item hash of the stored body and never made up; the step is source "forward-move" with the same evidence as MERGED. A ticket with no body in FILE, or
whose body fails bifrost.ready.ready_lint, stays refused exactly as without --bodies (exit 1, the row named with file:line, the reason, nothing written). T07, T13, T17 stay refused. Without --bodies nothing changes.
--skip-ready-lint (opt-in, off by default; only for tickets already merged under the old ledger; needs --bodies and --done-check, else exit 2): the lint verdict is not required, but the body must still be in FILE and have a five-item section, because body_hash is
bifrost.ready.five_items_hash of it (the same call ready_passed_event makes). The ready event's evidence then adds ready_lint_skipped: [the lint codes the body fails] (no key when it passes). A body with no `## Five items` section (five_items_hash is None)
takes body_hash = whole_body_hash(body), the sha256 hexdigest of the WHOLE stored body (utf-8), and its evidence adds hash_basis "no five-item section; whole-body hash" (coordinator ruling (a), 29-11 18:11); a body with a section has no hash_basis key.
Each step is one ledger.submit: source "back-move" (backward rows) or "forward-move" (MERGED), source_id <ticket>:<STEP>:<ts>, so a repeat is a duplicate. A back step given --done-check TEXT writes it in its evidence too ({back_move, done_check}); without it the evidence is {back_move} as before.
Default: a dry run on a COPY. --apply first replays the plan on a copy and writes only if the copy ends at the target.
  python3 -m bifrost.back_move --db ledger.sqlite --ts SECONDS --ticket ID --to 0|1|2|3|4|4R|5|6 [--done-check TEXT] [--bodies FILE [--skip-ready-lint]] [--apply]      (from engine/)
--kv: the stage move runs against a kv_ledger.KVLedger (run_kv(kvl, ticket, to, apply, done_check)); the CLI opens the live bucket (kv_ledger.open_live) and prints NOT CHECKED, exit 2, when it cannot be reached. To 1 only engine stage 2 moves: engine 0, 3, 4, 4R, 5, 6 are refused (exit 1), nothing written; the write carries the key back_move_key and if_rev.
Exit: 0 done or nothing to do, 1 refused (no legal path, a step not accepted, or the copy does not end at the target), 2 bad input or not checked (no ticket, no db, no --done-check for a forward target, engine failure). Standard library only."""
import argparse
import asyncio
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from collections import deque
from pathlib import Path

from . import regfile, db, kv_ledger, ledger, ready
from .decide import EngineError

BACK_EVENTS = ("PR_REVERTED", "QA_FAILED", "BUILD_STOPPED", "BODY_CHANGED")
FORWARD_EVENTS = ("MERGED",)         # the only forward row with no `when`/`ctx` that is a fact of the ticket's own done-check, not a verdict (T27)
VERDICTS = {                         # rows with no guard in the table that still carry a fact this tool lacks: never typed in by this tool
    "QA_PASSED": "a QA verdict",
    "READY_CHECK_PASSED": "a ready-check verdict: the event must carry body_hash (bifrost/ready.py:42, effect lock five_item_hash)",
}
FWD_SOURCE = "forward-move"
WHOLE_BODY_BASIS = "no five-item section; whole-body hash"
FWD_TARGETS = ("2", "3", "4", "4R", "5", "6")     # every target but 0 and 1 needs --done-check; one the table cannot reach from here is refused with the blocking row
SOURCE, ACTOR, ROLE = "back-move", "back-move", "Dum-E"      # Dum-E is the one ledger writer (ledger.QA_RESULT_ROLES); the actor names this tool
RULES = Path(__file__).resolve().parent.parent.parent / "rules" / "transitions.json"


def load_rules(path=None):
    return json.loads(regfile.read_regular_text(str(path or os.environ.get("BIFROST_TRANSITIONS") or RULES)))


def plan(rules, frm, to, ready_ok=False):
    """-> [(state before, event, state after)] shortest chain, [] when already there, None when the table has no emittable path."""
    if frm == to:
        return []
    events = BACK_EVENTS + FORWARD_EVENTS if to == "5" else BACK_EVENTS      # MERGED only to reach 5: never as a detour (a merge that did not happen is not recorded to get to 2)
    if ready_ok and frm == "0":      # --bodies: T03 only as the first step out of stage 0
        events = events + ("READY_CHECK_PASSED",)
    edges = {}
    for r in rules["rows"]:
        if r["event"] in events and not r["when"] and not r["ctx"] and r["to"] != "=":
            for s in r["from"]:
                if s != r["to"]:
                    edges.setdefault(s, []).append((r["event"], r["to"]))
    seen, q = {frm: None}, deque([frm])
    while q:
        s = q.popleft()
        for ev, nxt in edges.get(s, []):
            if nxt not in seen:
                seen[nxt] = (s, ev)
                if nxt == to:
                    out = []
                    while seen[nxt]:
                        p, e = seen[nxt]
                        out.append((p, e, nxt))
                        nxt = p
                    return out[::-1]
                q.append(nxt)
    return None


def _guard_line(row, key):
    """The line of rules/transitions.json where this row's `when`/`ctx` (key) is written; 0 when not found."""
    src = regfile.read_regular_text(str(os.environ.get("BIFROST_TRANSITIONS") or RULES)).split("\n")
    start = next((i for i, ln in enumerate(src) if ln.strip() == '"id": "%s",' % row["id"]), None)
    if start is None:
        return 0
    for i in range(start, len(src)):
        if src[i].strip().startswith('"%s"' % key):
            return i + 1
    return 0


def blockers(rules, frm, to):
    """Why there is no emittable path: the shortest chain over ALL rows (guards ignored), each step that this tool must not emit named with its guard. -> list of lines (one 'no path' line when even that chain is absent)."""
    edges = {}
    for r in rules["rows"]:
        if r["to"] != "=":
            for s in r["from"]:
                if s != r["to"]:
                    edges.setdefault(s, []).append((r, r["to"]))
    seen, q = {frm: None}, deque([frm])
    while q:
        s = q.popleft()
        for r, nxt in edges.get(s, []):
            if nxt not in seen:
                seen[nxt] = (s, r)
                q.append(nxt)
    if to not in seen:
        return ["no row of rules/transitions.json leads from %s to %s" % (frm, to)]
    chain, n = [], to
    while seen[n]:
        p, r = seen[n]
        chain.append((p, r, n))
        n = p
    out = []
    for p, r, n in chain[::-1]:
        what = "%s %s (%s -> %s)" % (r["id"], r["event"], p, n)
        if r["when"] or r["ctx"]:
            key = "when" if r["when"] else "ctx"
            need = {k: v if isinstance(v, list) else [v] if not isinstance(v, bool) else v for k, v in (r[key]).items()}
            out.append("blocked at %s: the event needs %s %s (rules/transitions.json:%d; engine guard engine/xstate/transitions.mjs:19-21): a fact this tool does not have, so it is not invented" % (what, key, need, _guard_line(r, key)))
        elif r["event"] in VERDICTS:
            out.append("blocked at %s: %s, never typed in by this tool (rules/transitions.json:%d)" % (what, VERDICTS[r["event"]], _guard_line(r, "from")))
        elif r["event"] not in BACK_EVENTS + FORWARD_EVENTS:
            out.append("blocked at %s: this tool does not emit %s events (rules/transitions.json:%d)" % (what, r["event"], _guard_line(r, "from")))
    return out


def whole_body_hash(body):
    """sha256 hexdigest (utf-8) of the whole stored body: the body_hash of a body with no five-item section (same family and encoding as ready.five_items_hash, which stays unchanged)."""
    return hashlib.sha256(body.encode()).hexdigest()


def _replay(con, ticket, steps, ts, done_check=None, body=None, skip_lint=False):
    """Submit each step. -> (lines, ok). Stops at the first step that is not accepted."""
    lines = []
    for before, ev, after in steps:
        sid = "%s:%s:%d" % (ticket, ev, ts)
        fwd = ev in FORWARD_EVENTS or ev == "READY_CHECK_PASSED"
        evidence = {"forward_move": sid, "done_check": done_check} if fwd else {"back_move": sid}
        if not fwd and isinstance(done_check, str) and done_check.strip():
            evidence["done_check"] = done_check      # a back step records the done-check it was given too: {back_move, done_check}
        if ev == "READY_CHECK_PASSED" and skip_lint:
            codes = ready.ready_lint(body)[2]
            if codes:
                evidence = {**evidence, "ready_lint_skipped": codes}      # the skip is visible in the ledger; a passing body carries no such key
        if ev == "READY_CHECK_PASSED" and skip_lint and ready.five_items_hash(body) is None:
            evidence = {**evidence, "hash_basis": WHOLE_BODY_BASIS}
            event = ready.ready_passed_event(body, evidence=evidence)
            event["body_hash"] = whole_body_hash(body)      # no section: the hash of the whole stored body, said so in the evidence
        else:
            event = ready.ready_passed_event(body, evidence=evidence) if ev == "READY_CHECK_PASSED" else {"type": ev, "evidence": evidence}      # the seed_stage call: body_hash from the stored body
        env = {"ticket": ticket, "source": FWD_SOURCE if fwd else SOURCE, "source_id": sid, "event": event, "actor": ACTOR, "role": ROLE, "ts": ts}
        got = ledger.submit(con, env, now=ts)
        now = (ledger.load_state(con, ticket) or {}).get("state")
        lines.append("%s: %s -[%s]-> %s (%s%s)" % (ticket, before, ev, now, got["status"], ", " + got["reason"] if got.get("reason") else ""))
        if got["status"] != "accepted":
            return lines, False
    return lines, True


def _copy_open(path, d):
    copy = os.path.join(d, "copy.db")
    fd = regfile.open_fd(path)      # opened once, no size cap: a FIFO swapped in after the isfile check is refused; sqlite reads THIS file, not the path again
    con = None
    try:
        src = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
        try:
            con = db.connect(copy)
            src.backup(con)
            return db.migrate(con)
        except BaseException:
            if con is not None:
                con.close()      # the copy connection is closed on the error path too
            raise
        finally:
            src.close()
    finally:
        os.close(fd)


def run(path, ts, ticket, to, apply=False, done_check=None, bodies=None, skip_lint=False):
    """-> (exit code, output lines)."""
    if to in FWD_TARGETS and not (isinstance(done_check, str) and done_check.strip()):
        return 2, ["not checked: a forward target (--to %s) needs --done-check TEXT (the done-check comment id or time)" % to]
    if to not in ("0", "1") + FWD_TARGETS or isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0 or not ticket or not os.path.isfile(path):
        return 2, ["not checked: needs an existing --db, --ts whole seconds above 0, a ticket and --to 0, 1, 2, 3, 4, 4R, 5 or 6"]
    if skip_lint and (bodies is None or not (isinstance(done_check, str) and done_check.strip())):
        return 2, ["not checked: --skip-ready-lint needs --bodies FILE and --done-check TEXT"]
    try:
        with tempfile.TemporaryDirectory() as d:
            con = _copy_open(path, d)
            try:
                st = ledger.load_state(con, ticket)
                if st is None:
                    return 2, ["not checked: ticket %s is not in the ledger" % ticket]
                rules = load_rules()
                steps = plan(rules, st["state"], to, ready_ok=bodies is not None)
                body = (bodies or {}).get(ticket)
                if steps and any(e == "READY_CHECK_PASSED" for _, e, _ in steps):
                    why = None
                    if not isinstance(body, str):
                        why = "no stored body for %s in --bodies, so no body_hash: the ready check is not made up" % ticket
                    else:
                        ok_lint, _n, codes = ready.ready_lint(body)
                        if not ok_lint and not skip_lint:
                            why = "the stored body of %s fails the ready lint (%s)" % (ticket, ", ".join(codes))
                    if why:
                        return 1, blockers(rules, st["state"], to) + ["refused: %s (the ticket was not touched)" % why]
                    if not (isinstance(done_check, str) and done_check.strip()):
                        return 2, ["not checked: the ready step needs --done-check TEXT"]
                if steps is None:
                    return 1, blockers(rules, st["state"], to) + ["refused: no legal path from %s to %s with %s in the transition table (the ticket was not touched)" % (st["state"], to, ", ".join(BACK_EVENTS + FORWARD_EVENTS))]
                if not steps:
                    return 0, ["%s already at %s: nothing to do" % (ticket, to)]
                lines, ok = _replay(con, ticket, steps, ts, done_check, body, skip_lint)
                end = (ledger.load_state(con, ticket) or {}).get("state")
            finally:
                con.close()
            if not ok or end != to:
                return 1, lines + ["refused: the copy does not end at %s (ends at %s%s); nothing was written to the db" % (to, end, "" if ok else ", a step was not accepted")]
        if not apply:
            return 0, lines + ["dry run %s: %d step(s), the copy ends at %s; the db was not touched (add --apply)" % (ticket, len(steps), to)]
        con = db.migrate(db.connect(path))
        try:
            lines, ok = _replay(con, ticket, steps, ts, done_check, body, skip_lint)
            end = (ledger.load_state(con, ticket) or {}).get("state")
        finally:
            con.close()
        if not ok or end != to:
            return 1, lines + ["refused: the db ends at %s, not %s (a step was not accepted)" % (end, to)]
        return 0, lines + ["applied %s: %d step(s), now at %s" % (ticket, len(steps), to)]
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict) as e:
        return 2, ["not checked: %s" % e]


def _kv_refusal(kvl, e):
    """Only the guard's own refusal is a refusal (exit 1, never bypassed); any other failure of the write is not checked."""
    if isinstance(e, kv_ledger.QueueUnreachable):      # row 2276: the queue is down, nothing was written, no fallback
        return 2, kv_ledger.QUEUE_UNREACHABLE
    guard_refusal = getattr(kvl.guard, "DirectWriteRefused", ())
    if guard_refusal and isinstance(e, guard_refusal):
        return 1, "REFUSED by the guard: %s" % e
    return 2, "NOT CHECKED: the write failed: %s: %s" % (type(e).__name__, e)


def _one_line(text):
    """PURE. True when text is one line: no control character (tab, newline, escape ...) and no Unicode line or paragraph separator."""
    return not any(ord(c) < 32 or ord(c) == 127 or c in "\x85\u2028\u2029" for c in text)


def plan_kv(ticket, row, to, done_check=None):
    """PURE decision of --kv over one row dict (None = no row). -> dict(code, lines, move): code/lines are final when move is None; else move = dict(step, reason, frm, to, sub, changed) and the lines come from kv_lines().
    A forward move (to a higher KV stage) needs done_check; it goes into the guard's reason, the KV row holds no event."""
    to = str(to)
    if row is None:
        return dict(code=2, lines=["NOT CHECKED: %s: ticket has no row in the KV, nothing written" % ticket], move=None)
    if not isinstance(row, dict):      # row 2191 AP2: a stored row that is not an object is NOT CHECKED for this ticket
        return dict(code=2, lines=["NOT CHECKED: %s: the stored row is a %s, not an object, nothing written" % (ticket, type(row).__name__)], move=None)
    cur = row.get("stage")
    if kv_ledger.numbering_of(row) is None:
        return dict(code=2, lines=["NOT CHECKED: %s: stage_numbering %r is not 1 or 2, nothing written" % (ticket, row.get("stage_numbering"))], move=None)
    try:
        want = kv_ledger.plan_for_row(row, to)[0]
    except kv_ledger.NotChecked as e:
        return dict(code=2, lines=["NOT CHECKED: %s: %s, nothing written" % (ticket, e)], move=None)
    if kv_ledger.numbering_of(row) == 2:      # the KV numbers of a numbering 2 row are engine stages: the forward test compares engine stages, never a new number with an old one
        try:
            cur = kv_ledger.engine_view(row)[0]
        except kv_ledger.NotChecked as e:      # row 1878 step 6b: a stage 7 or 8 row is refused
            return dict(code=2, lines=["NOT CHECKED: %s: %s, nothing written" % (ticket, e)], move=None)
    if isinstance(cur, bool) or not isinstance(cur, int):      # row 2191 AP1: a stage that cannot be read never skips the gate
        return dict(code=2, lines=["NOT CHECKED: %s: the row's stage %r (sub_state %r) cannot be read, so the done-check gate cannot be applied, nothing written" % (ticket, row.get("stage"), row.get("sub_state"))], move=None)
    has_check = isinstance(done_check, str) and bool(done_check.strip())
    if has_check and not _one_line(done_check):      # row 2191 AP3: the text goes into the guard's reason
        return dict(code=2, lines=["NOT CHECKED: %s: --done-check must be one line of text without control characters, nothing written" % ticket], move=None)
    if cur < want and not has_check:
        return dict(code=2, lines=["NOT CHECKED: %s: a forward move (KV %s -> %s) needs --done-check TEXT, nothing written" % (ticket, cur, want)], move=None)
    if cur < want and want != cur + 1:      # row 2191 AP1 (Romanoff PM 07-12): forward moves go one stage at a time
        return dict(code=2, lines=["NOT CHECKED: %s: a forward move goes one stage at a time (KV %s -> %s skips a stage), nothing written" % (ticket, cur, want)], move=None)
    reason = "back_move to %s" % to + (" done_check %s" % done_check if has_check else "")
    try:
        m = kv_ledger.plan_move(row, ticket, to)
    except kv_ledger.NotChecked as e:
        return dict(code=2, lines=["NOT CHECKED: %s: %s, nothing written" % (ticket, e)], move=None)
    m = dict(m, step=to, reason=reason)
    if not m["changed"]:
        return dict(code=0, lines=["%s already at KV stage %s: nothing to do" % (ticket, m["to"])], move=None)
    return dict(code=0, lines=None, move=m)


def kv_lines(ticket, move, apply):
    """PURE report line of a planned move (applied when `apply` and the write went through)."""
    if apply:
        return ["applied %s: KV stage %s -> %s" % (ticket, move["frm"], move["to"])]
    return ["dry run %s: KV stage %s -> %s; the KV was not touched (add --apply)" % (ticket, move["frm"], move["to"])]


KEY_FIELD = "back_move_key"      # the idempotency key of the last back move to 1, written on the row in the same write as the stage


def move_key(ticket, frm, to, event_id=None):
    """PURE. The idempotency key of a back move: <ticket>:<from engine stage>><to engine stage>:<stop event id, empty when none is given>."""
    return "%s:%s>%s:%s" % (ticket, frm, to, event_id if event_id is not None else "")


def run_kv(kvl, ticket, to, apply=False, done_check=None, event_id=None):
    """--kv, thin I/O: read the row, decide with plan_kv, write through KVLedger.move only when apply. -> (exit code, lines).
    To 1 (T10, BUILD_STOPPED): only a row at engine stage 2 moves, any other engine stage (0, 3, 4, 4R, 5, 6) is refused (exit 1, nothing written); the write carries the key move_key(ticket, 2, 1, event_id) in the row field back_move_key
    and passes if_rev, the revision this call read; a row already at 1 holding the same key is a duplicate (exit 0, nothing written). Other targets are as before."""
    try:
        got = kvl.get(ticket)
    except kv_ledger.NotChecked as e:
        return 2, [str(e) if str(e).startswith("NOT CHECKED") else "NOT CHECKED: %s: %s, nothing written" % (ticket, e)]
    except Exception as e:      # row 2152 AP1: a stored value that is not JSON, or any other failed read, is one NOT CHECKED line
        return 2, ["NOT CHECKED: %s: read failed: %s, nothing written" % (ticket, type(e).__name__)]
    row = got[0] if got else None
    if row is not None and not isinstance(row, dict):
        return 2, ["NOT CHECKED: %s: the stored row is a %s, not an object, nothing written" % (ticket, type(row).__name__)]
    key = None
    if isinstance(event_id, str) and not event_id.strip():
        event_id = None      # row 2152: an empty --event-id is no id
    if str(to) == "1" and isinstance(row, dict):
        if isinstance(row.get("stage"), bool) or not isinstance(row.get("stage"), int):      # row 2152 AP2: a real int before any duplicate decision (True and 1.0 == 1)
            return 2, ["NOT CHECKED: %s: stage %r is not a whole number, nothing written" % (ticket, row.get("stage"))]
        if row.get("stage") == 1 and kv_ledger.numbering_of(row) == 2 and row.get("sub_state") is None and event_id is not None and row.get(KEY_FIELD) == move_key(ticket, 2, 1, event_id):      # no stop id: a key cannot tell a retry from a new stop, so no duplicate
            return 0, ["%s: duplicate, already moved to KV stage 1 with key %s: nothing written" % (ticket, row.get(KEY_FIELD))]
        try:
            checked, eng = kv_ledger.numbering_of(row) == 2, kv_ledger.engine_view(row)[0] if kv_ledger.numbering_of(row) == 2 else None
        except kv_ledger.NotChecked:
            checked, eng = False, None      # not a numbering 2 row in 0..6: plan_kv says NOT CHECKED
        if checked and eng not in (1, 2):
            return 1, ["REFUSED %s: engine stage %s does not go back to 1 (only engine stage 2, T10), nothing written" % (ticket, row.get("stage") if row.get("sub_state") is None else "%s %s" % (row.get("stage"), row.get("sub_state")))]
        key = move_key(ticket, 2, 1, event_id)
    p = plan_kv(ticket, row, to, done_check)
    if p["move"] is None:
        return p["code"], p["lines"]
    m = p["move"]
    if str(to) == "1":
        if isinstance(got[1], bool) or not isinstance(got[1], int) or got[1] <= 0:      # row 2152 AP5: the revision of the read is a positive int
            return 1, ["REFUSED %s: the revision %r of the read is not a positive whole number, nothing written" % (ticket, got[1])]
    if apply:
        try:
            kvl.move(ticket, m["step"], "back_move", m["reason"], apply=True, fields={KEY_FIELD: key} if key else None, if_rev=got[1], allow_hashless=True, **({"drop": ("entry_head",)} if key else {}))      # row 2204: the sha the branch was cut on goes in the same write
        except (Exception, asyncio.CancelledError) as e:      # row 2152: a cancelled write may have committed too
            code, msg = _kv_refusal(kvl, e)
            lost = "wrong last sequence" in str(e).lower() or "wronglast" in type(e).__name__.lower()      # the store's stale-revision error: nothing was written
            if code == 2 and not isinstance(e, kv_ledger.NotChecked) and not lost:      # row 2152 AP4: a write that raised may have committed: not 'nothing written'
                return code, ["%s: %s (whether the write landed is NOT CHECKED: read the row)" % (ticket, msg)]
            return code, ["%s: %s (nothing written)" % (ticket, msg)]
    return 0, kv_lines(ticket, m, apply)


# ---- row 2220: a PR_REVERTED collector event -> the T29 / T34 move (headless; the human CLI above is unchanged)
REVERT_BY = "back-move"      # the engine identity of every revert write: never the reverter, never an agent or a person
REVERT_KEY = "revert_event"      # marker written with the T29 move: {revert_pr, reverted_pr}; a repeat of the same event finds it and writes nothing
REVERT_CLEARED = ("scan", "checks", "approval", "approvals")      # T29 effect.clear: row fields dropped on the move (and gh_state.checks, which holds the Scan runs)
REVERT_STALE = ("entry_head", "ready_hash", "qa")      # belong to the reverted build (its head, its body hash, its QA runs): a row back at stage 2 starts those again; gh_state.merge_sha goes too
_TICKET = re.compile(r"[0-9]{1,9}\Z", re.ASCII)
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}\Z")
MAX_TEXT = 1000


def _pos_int(x):
    return isinstance(x, int) and not isinstance(x, bool) and 0 < x < 10 ** 9


def revert_branch(ticket, revert_pr):
    """PURE. The fresh branch of a T29 move, row-<ticket>-revert-<revert PR>, cut from main by the branch order; None when it cannot be built safely (ticket not digits only, PR not a positive int, name fails the branch rule or has '..')."""
    if not (isinstance(ticket, str) and _TICKET.match(ticket) and _pos_int(revert_pr)):
        return None
    name = "row-%s-revert-%d" % (ticket, revert_pr)
    return name if _BRANCH.match(name) and ".." not in name else None


def revert_problem(ev):
    """PURE. Why a PR_REVERTED event cannot be used (text), or None. Hostile values are refused here, before any row or branch is touched."""
    if not isinstance(ev, dict):
        return "the event is not an object"
    if ev.get("source") != "github":
        return "the event is not from github"
    if not (isinstance(ev.get("ticket"), str) and _TICKET.match(ev["ticket"])):
        return "the event has no usable ticket (%s)" % ("none" if ev.get("ticket") is None else "not digits only")
    if not _pos_int(ev.get("revert_pr")):
        return "the revert PR number is not a positive whole number"
    if not _pos_int(ev.get("reverted_pr")):
        return "the revert names no original PR"
    for k, v in ev.items():
        if isinstance(v, str) and len(v) > MAX_TEXT:
            return "field %s is longer than %d characters" % (str(k)[:40], MAX_TEXT)
    if "branch" in ev and not (isinstance(ev["branch"], str) and _BRANCH.match(ev["branch"]) and ".." not in ev["branch"]):
        return "the branch name is not a safe name"
    return None


def revert_plan(row, ev):
    """PURE over one valid event and its KV row. -> ("move", new row, line) T29 | ("request", key, payload) T34 | ("dup", line) | ("nc", reason, permanent). Writes nothing.
    The row must be numbering 2 at engine 5 (T29) or 6 (T34) and name the reverted PR as its own; the lead (owner, builder) is the row's, nothing is read from the event's actor."""
    t, rp, op = ev["ticket"], ev["revert_pr"], ev["reverted_pr"]
    if not isinstance(row, dict):
        return "nc", "ticket %s has no row in the KV" % t, True
    try:
        st = kv_ledger.row_engine_stage(row, t)[0]
    except kv_ledger.NotChecked as e:
        return "nc", str(e), False
    mark = row.get(REVERT_KEY)
    if isinstance(mark, dict) and mark.get("reverted_pr") == op and st not in (5, 6):      # the row was already sent back for this PR (by this revert or an earlier one) and may have moved on since (stage 2, 3, 4): the event is spent
        return "dup", "%s: duplicate, the revert of PR %d (revert PR %d) is already recorded (row sent back by revert PR %s, now engine stage %s): nothing written" % (t, op, rp, mark.get("revert_pr"), st)
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    pr = row.get("pr") if row.get("pr") is not None else g.get("pr")
    if pr != op:
        return "nc", "ticket %s: the row's PR is %r, not the reverted PR %d" % (t, pr, op), True
    if st == 6:
        return "request", "REVERT_TICKET:%s:%d" % (t, rp), {"kind": "new_ticket", "state": "0", "from_ticket": t, "revert_pr": rp, "reverted_pr": op}
    if st != 5:
        return "nc", "ticket %s is at engine stage %s: T29 needs 5 and T34 needs 6" % (t, st), False
    branch = revert_branch(t, rp)
    if branch is None:
        return "nc", "ticket %s: no safe branch name can be built" % t, True
    new = kv_ledger.plan_move(row, t, "2")["new"]
    for k in REVERT_CLEARED:
        new.pop(k, None)
    if isinstance(new.get("gh_state"), dict):
        new["gh_state"] = {k: v for k, v in new["gh_state"].items() if k != "checks"}
    for k in REVERT_STALE:
        new.pop(k, None)
    if isinstance(new.get("gh_state"), dict):
        new["gh_state"] = {k: v for k, v in new["gh_state"].items() if k != "merge_sha"}
    new["branch"] = branch
    new[REVERT_KEY] = {"revert_pr": rp, "reverted_pr": op}
    return "move", new, "KV stage 5 -> 2 on fresh branch %s, lead %s kept" % (branch, row.get("owner"))


def run_reverts(kvl, events, apply=False, requester=None, done=()):
    """Thin I/O. Each PR_REVERTED event of `events`, one at a time (the row re-read for each): T29 = one compare-and-set write of the row (kv_ledger KVLedger.write_row) at stage 2 (by REVERT_BY), T34 = one requester("ticket.request", payload, key) (Dum-E files it; no gh here), the row stays.
    Dry unless apply: lines say what would be done, nothing is written or requested. `done` = request keys already made (a repeat makes none). Other event names are skipped.
    -> {lines, moved [tickets], requested [keys], not_checked [lines], handled [events to drop], kept [events to offer again]}. A failed read, write, refusal or request names the row, leaves it as it was and keeps the event; an event that can never work is NOT CHECKED and dropped."""
    out = dict(lines=[], moved=[], requested=[], not_checked=[], handled=[], kept=[])
    done = set(done)

    def nc(ev, why, keep):
        out["not_checked"].append("NOT CHECKED: revert event: %s%s" % (why, " (kept for the next run)" if keep else ""))
        out["kept" if keep else "handled"].append(ev)
    for ev in events:
        if not (isinstance(ev, dict) and ev.get("name") == "PR_REVERTED"):
            continue
        why = revert_problem(ev)
        if why:
            nc(ev, why, False)
            continue
        t = ev["ticket"]
        try:
            got = kvl.get(t)
        except kv_ledger.NotChecked as e:
            nc(ev, "%s: %s" % (t, e), True)
            continue
        row = got[0] if got else None
        p = revert_plan(row, ev)
        if p[0] == "nc":
            nc(ev, p[1], not p[2])
        elif p[0] == "dup":
            out["lines"].append(p[1])
            out["handled"].append(ev)
        elif p[0] == "request":
            key = p[1]
            if key in done:
                out["lines"].append("%s: duplicate, request %s already made: nothing requested" % (t, key))
                out["handled"].append(ev)
            elif not apply:
                out["lines"].append("dry run %s: would request one new ticket in Backlog (%s); the row stays Released; nothing requested (live flag off)" % (t, key))
            elif not callable(requester):
                nc(ev, "%s: no ticket requester is wired, nothing requested" % t, True)
            else:
                try:
                    res = requester("ticket.request", p[2], key)
                    ok = isinstance(res, dict) and res.get("status") in ("done", "noop")
                    why = "the requester said %s" % (res.get("status") if isinstance(res, dict) else None)
                except Exception as e:      # noqa: BLE001  (a failed request is kept, the rest go on)
                    ok, why = False, "the requester raised %s" % type(e).__name__
                if ok:
                    done.add(key)
                    out["requested"].append(key)
                    out["handled"].append(ev)
                    out["lines"].append("requested %s: one new ticket in Backlog (%s); the row stays Released" % (t, key))
                else:
                    nc(ev, "%s: %s" % (t, why), True)
        else:
            if not apply:
                out["lines"].append("dry run %s: %s; nothing written (live flag off)" % (t, p[2]))
                continue
            try:
                kvl.write_row(t, p[1], got[1], row, "back_move", "back_move to 2 PR_REVERTED revert PR %d of PR %d" % (ev["revert_pr"], ev["reverted_pr"]), by=REVERT_BY)
            except Exception as e:      # noqa: BLE001  (the guard's refusal and every other failure: the row stays as it was)
                nc(ev, _kv_refusal(kvl, e)[1].replace("NOT CHECKED: ", "").replace("REFUSED", "refused") + " (ticket %s unchanged)" % t, True)
                continue
            out["moved"].append(t)
            out["handled"].append(ev)
            out["lines"].append("applied %s: %s" % (t, p[2]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db")
    ap.add_argument("--ts")
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--to", required=True)
    ap.add_argument("--done-check", default=None, help="forward targets only: the done-check reference (comment id or time) written into the evidence")
    ap.add_argument("--bodies", default=None, help="JSON {ticket: issue body}, the seed_stage bodies file: lets a ticket at stage 0 take READY_CHECK_PASSED from its stored body")
    ap.add_argument("--skip-ready-lint", action="store_true", help="only for tickets already merged under the old ledger; needs --bodies and --done-check. The lint verdict is not required; body_hash is the five-item hash of the stored body, or, when it has no five-item section, the sha256 of the WHOLE stored body with evidence hash_basis 'no five-item section; whole-body hash'")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--event-id", default=None, help="--kv --to 1 only: the stop event id, part of the idempotency key, so a new stop is not a duplicate (build_progress_tick passes <ticket>:BUILD_STOPPED:<since>)")
    ap.add_argument("--kv", action="store_true", help="move on the live KV ledger (the NATS bucket ITEMS; dry unless --apply); NOT CHECKED, exit 2, when it cannot be reached; no --db is opened")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        kvl = kv_ledger.cli_open("back-move")
        if kvl is None:
            return 2
        worst = 0
        try:
            for t in [x.strip() for x in a.ticket.split(",") if x.strip()] or [a.ticket]:
                code, lines = run_kv(kvl, t, a.to, apply=a.apply, done_check=a.done_check, event_id=a.event_id)
                for ln in lines:
                    print(ln, file=sys.stderr if code == 2 else sys.stdout)
                worst = max(worst, code)
        finally:
            kvl.close()
        return worst
    if not (a.db and a.ts):
        ap.error("--db and --ts are required without --kv")
    try:
        ts = int(a.ts)
    except ValueError:
        ts = 0
    bodies = None
    if a.bodies:
        try:
            bodies = regfile.read_json(a.bodies)
            if not isinstance(bodies, dict):
                raise ValueError("the bodies file is not a JSON object {ticket: body}")
        except (OSError, ValueError) as e:
            print("not checked: --bodies: %s" % e, file=sys.stderr)
            return 2
    worst = 0
    for t in [x.strip() for x in a.ticket.split(",") if x.strip()] or [a.ticket]:      # --ticket 1485,1534: one run per ticket, each on its own copy; the exit code is the worst (2 over 1 over 0)
        code, lines = run(a.db, ts, t, a.to, apply=a.apply, done_check=a.done_check, bodies=bodies, skip_lint=a.skip_ready_lint)
        for ln in lines:
            print(ln, file=sys.stderr if code == 2 else sys.stdout)
        worst = max(worst, code)
    return worst


if __name__ == "__main__":
    sys.exit(main())
