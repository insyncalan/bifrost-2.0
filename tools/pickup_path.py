#!/usr/bin/env python3
"""W5-1c: the pick-up path (design v2.0, "Stage 1 Ready for Build -> 2 Build"), one command.
For each ticket, in the order given: (1) gather the facts of the row (queue, claims, dependencies, files, bodies, ready-check hashes come ONLY from input files; the ticket's stage and the
tickets in stages 2-4 come from the ledger; the head is the main sha, `git rev-parse origin/main` unless --head is given); (2) record PICKUP_REQUESTED (by the relay role, quoting the pickup words; --quote is required);
(3) run the entry check (bifrost.entry_check) and record BUILD_ENTRY_CHECKED; (4) on a pass, order the branch `row-<ticket>` from the head through Dum-E (git.ref.create) and, only when Dum-E answers
done/noop, record BRANCH_CREATED. A failing check keeps the ticket in Ready for Build with the reason logged; no branch is ordered.

Input files (JSON; a file that is not given leaves its facts "not checked", which fails the check): --queue ["1388", ...] ranked list, top first (a ticket that the ledger shows past stage 1 is skipped);
--claims {ticket: [owners]}; --deps {ticket: [{ticket, merged}]}; --files {ticket: [paths]} (the files each ticket names plus the real diff files of its open PRs; used for the ticket and for the tickets in
stages 2-4); --repos {ticket: Dum-E repo name} with --heads {repo: full main sha of that repo} (#2117: the branch row-<ticket> is ordered in the ticket's repo at that repo's main sha, BEFORE the KV move; no --repos = the old one-repo path); --merged-prs {ticket: {prs: [{pr, repo, state, date}], done_check, split}} (#2125: the PRs the issue cites and their state; the entry check skips a row whose work is already on main; given but no entry for the ticket = NOT CHECKED; absent: that check is not run); --open-prs {row: {"pr": N, "files": [paths]}} (the open pull requests of every row, made by the caller from GitHub; the tool never calls GitHub; file_clash also compares with these, any stage; absent: stages 2-4 only, and the row says NOT CHECKED); --bodies {ticket: body text}; --stamps {ticket: current|stale|none} (the REVIEW stamp, read on the tower), --adds {ticket: [files the ticket adds]} with --on-main [paths on origin/main] (a file in both is refused); the ready lint and the named tests come from the body; --ready-hash {ticket: hash} is an explicit OVERRIDE of five_hash.ready. Without it, five_hash.ready = the body_hash the Ready check records on the ticket's last READY_CHECK_PASSED event; only when that event has none, the ledger's last body_hash (TICKET_CREATED / BODY_CHANGED / BODY_CHANGED_IN_FLIGHT) before it (body_hash events after it are ignored). No READY_CHECK_PASSED and no override: not checked (None). five_hash.now = bifrost.ready.five_items_hash(body), the one function for the now side.

  python3 tools/pickup_path.py 1388 1389 --db ledger.sqlite --quote "<the pickup words and time>" --queue q.json ... [--submit]
Dry run is the DEFAULT: the same steps run on a temporary copy of the ledger, nothing is written, no Dum-E call is made; the facts and the entry-check result are printed. --submit writes.
--kv: the LIVE KV (bucket ITEMS, opened by kv_ledger.open_live(by='pickup-path'); run with the tower python): the stage (engine stage by name, KV 7 = 5, KV 8 = 6; KV 3..6 provisional without sub_state), the tickets in stages 2-4, the queue skip, the Ready hash (row field ready_hash) and the entry head of a stage 2 ticket (row field entry_head) are read from the rows. A row without the field says 'NOT CHECKED: the KV row has no ready_hash' (or entry_head) for that ticket only; the others go on. A failed or not checked ticket is skipped with its reason and never blocks the queue (the queue top leaves out the tickets already planned that passed their entry check or truly failed a gate; a planned ticket with only unread gates, a failed KV key or no KV row stays in the walk: the top is NOT CHECKED). The planning is pure: bifrost.kv_pickup_plan. A --ready-hash file still counts as the explicit override.
Dry is the DEFAULT in --kv: nothing is written. --kv --apply writes ONE guarded stage move 1 -> 2 per passing ticket (KVLedger.move) and orders the branch through Dum-E. A KV that cannot be reached prints its one NOT CHECKED line and exits 2: no fallback to --db.
A STOPPED ticket in --kv (its KV row has a `stopped` field that is not null) is picked (stage 1) or resumed (stage 2, branch order) only for its claim lead: the one owner of the ticket in the --claims file, the same text as --actor. Any other caller gets a skip line naming the lead and nothing is written (it is a skipped ticket in the exit code and uses no free slot). An unread or malformed claim, or a malformed `stopped` field (needs at as a number, reason, by), is NOT CHECKED: nothing is written. The ticket keeps its `stopped` field and its owner.
A stage-1 ticket that is NOT stopped is picked only when its claim lead (the one owner in the --claims file) is the KV row `owner` (compared after strip and casefold); another owner is a skip line and uses no slot, a row with no owner is picked with one NOT CHECKED line (row 1940).
Exit: 0 every ticket passed, 1 a ticket failed or was skipped, 2 not checked: an input or the ledger could not be read, or the engine failed."""
import argparse
import datetime
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import controls as ctl_mod, db, entry_check, gate_results, kv_ledger, kv_pickup_plan as kv_plan, ledger  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402
from bifrost.ready import five_items_hash, ready_lint, section_lines  # noqa: E402

ACTOR, DUME_ACTOR, SOURCE = "relay", "dume", "pickup_path"
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
INPUTS = ("queue", "claims", "deps", "files", "bodies", "ready_hash", "stamps", "adds", "on_main", "open_prs", "repos", "heads", "merged_prs")
TESTNAME = re.compile(r"\|\s*test\s*:\s*([\w./:#\[\]-]+)\s*$", re.I)


NULL_FILE = "null"      # what _load gives for an open-prs file whose content is JSON null: a non-map, so shape() marks it unread


MAX_DEPTH = 200      # row 2164: a JSON input nested deeper than this is NOT CHECKED, on any python (newer pythons parse a 100000-deep file without a RecursionError)


def _too_deep(text, limit=MAX_DEPTH):
    """PURE. True when the JSON text nests [ or { deeper than `limit` outside strings. One linear pass, no recursion."""
    depth, in_str, esc = 0, False, False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            if depth > limit:
                return True
        elif ch in "]}":
            depth -= 1
    return False


class TooDeep(ValueError):
    """row 2175: one input is nested deeper than MAX_DEPTH (or the parser ran out of room): that input only is NOT CHECKED."""


class TooDeepInput(str):
    """row 2175: what load_inputs puts in the place of an input that is too deep: a non-map, so shape() says it is unread (its own NOT CHECKED line) and the other inputs are still read."""


def _load(inputs, key):
    p = (inputs or {}).get(key)
    if not p:
        return None
    with open(p, encoding="utf-8") as fh:
        try:
            text = fh.read()
            if _too_deep(text):
                raise TooDeep("nested deeper than %d" % MAX_DEPTH)
            v = json.loads(text)
        except (RecursionError, MemoryError, TooDeep) as e:      # row 2175: a depth hit is its own error, so one input can be unread without stopping the others
            raise TooDeep("not checked: input file %s (%s) is nested deeper than %d or too large (%s)" % (key, p, MAX_DEPTH, type(e).__name__))
        except ValueError as e:      # ValueError = JSONDecodeError, UnicodeDecodeError or the depth limit above: one NOT CHECKED line for every unreadable file
            raise ValueError("not checked: input file %s (%s) is not valid JSON, too deeply nested (over %d) or too large (%s)" % (key, p, MAX_DEPTH, type(e).__name__))
    if v is None and key == "merged_prs":
        return []      # a given merged-prs file that holds null is given, not absent
    return NULL_FILE if v is None and key == "open_prs" else v      # a PRESENT open-prs file that says null is unread (nothing moves under --apply), not "no file"


def load_inputs(inputs):
    """row 2175: every input read; one nested deeper than MAX_DEPTH is a TooDeepInput marker (NOT CHECKED for that input only, nothing is moved on it), any other unreadable file is still the one NOT CHECKED abort."""
    out = {}
    for k in INPUTS:
        try:
            out[k] = _load(inputs, k)
        except TooDeep as e:
            log.warning("%s", e)
            out[k] = TooDeepInput("nested deeper than %d" % MAX_DEPTH)
    return out


def _strs(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _scalars(v):      # a claim entry: a list whose items are no list/dict; a non-text item (5, true) goes on to the owner gate, which says `owner is not a name` as on main
    return isinstance(v, list) and not any(isinstance(x, (list, dict)) for x in v)


def _deps_ok(v):
    return isinstance(v, list) and all(isinstance(x, dict) and isinstance(x.get("ticket"), (str, int)) and not isinstance(x.get("ticket"), bool) for x in v)


def _open_ok(v):
    return isinstance(v, dict) and _strs(v.get("files")) and not isinstance(v.get("pr"), (list, dict, bool))


UNREAD_HASH = "unread: the ready_hash entry is not text"


# per-ticket inputs: key -> (the type test of one entry, the words for the NOT CHECKED line)
SHAPES = {"claims": (_scalars, "a list of owner names"), "deps": (_deps_ok, "a list of {ticket, merged}"), "files": (_strs, "a list of paths"), "bodies": (lambda v: isinstance(v, str), "text"),
          "ready_hash": (lambda v: isinstance(v, str), "text"), "stamps": (lambda v: isinstance(v, str), "text"), "adds": (_strs, "a list of paths"), "repos": (lambda v: isinstance(v, str), "text")}


def _deep_line(k, v):
    return "NOT CHECKED: input %s is nested deeper than %d: not read" % (k.replace("_", "-"), MAX_DEPTH) if isinstance(v, TooDeepInput) else None


def shape(data):
    """Row 2164. PURE. -> (clean data, lines, open_unread). A whole input of the wrong type (queue, on_main, a map that is not a map) is None (unread); a wrong-type ENTRY of a per-ticket input is dropped, so the fact it feeds is
    unread (None, 'not checked' in the entry check) for that ticket only. lines = one `NOT CHECKED: input X, ticket T: ...` per dropped entry or file. open_unread: the open-prs fact is present but not wholly readable (--apply moves nothing then)."""
    clean, lines, open_unread = dict(data), [], False
    for k, (ok, what) in SHAPES.items():
        v = data.get(k)
        if v is None:
            continue
        if not isinstance(v, dict):
            clean[k] = None
            lines.append(_deep_line(k, v) or "NOT CHECKED: input %s is not a map of ticket to %s: not read" % (k.replace("_", "-"), what))
            continue
        clean[k] = {t: (e if ok(e) else UNREAD_HASH) if k == "ready_hash" else e for t, e in v.items() if ok(e) or k == "ready_hash"}      # an unread ready hash is a text that matches no hash: the row SKIPS, never picks (main skipped it)
        lines += ["NOT CHECKED: input %s, ticket %s: not %s: not read" % (k.replace("_", "-"), t, what) for t, e in v.items() if not ok(e)]
    q = data.get("queue")
    if q is not None and not (isinstance(q, list) and all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in q)):
        clean["queue"] = None
        lines.append(_deep_line("queue", q) or "NOT CHECKED: input queue is not a list of tickets: not read")
    om = data.get("on_main")
    if om is not None and not _strs(om):
        clean["on_main"] = None
        lines.append(_deep_line("on_main", om) or "NOT CHECKED: input on-main is not a list of paths: not read")
    op = data.get("open_prs")
    if op is None:
        open_unread = True      # missing: NOT CHECKED, nothing moves under --apply (the rows already carry NC_OPEN_PRS; a dry run is unchanged)
    else:
        if not isinstance(op, dict):
            clean["open_prs"], open_unread = None, True
            lines.append(_deep_line("open_prs", op) or "NOT CHECKED: input open-prs is not a map of row to {pr, files}: not read")
        else:
            clean["open_prs"] = {t: e for t, e in op.items() if _open_ok(e)}
            bad = [t for t, e in op.items() if not _open_ok(e)]
            open_unread = bool(bad)
            lines += ["NOT CHECKED: input open-prs, row %s: not {pr, files} with a list of paths: not read" % t for t in bad]
    return clean, lines, open_unread


def _get(m, t):
    return m.get(str(t)) if isinstance(m, dict) else None


def stage_of(con, t):
    r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
    return r[0] if r else None


def ledger_ready_hash(con, ticket):
    """The Five items hash the ticket was Ready with, or None (not checked): the body_hash the Ready check records on the ticket's LAST READY_CHECK_PASSED event; only when that event has none,
    the last body_hash (TICKET_CREATED / BODY_CHANGED / BODY_CHANGED_IN_FLIGHT) before it. Events after it are ignored. No READY_CHECK_PASSED: None."""
    r = con.execute("SELECT seq, body FROM event_log WHERE ticket = ? AND kind = 'READY_CHECK_PASSED' ORDER BY seq DESC LIMIT 1", (str(ticket),)).fetchone()
    if not r:
        return None
    h = json.loads(r[1]).get("body_hash")
    if h:
        return h
    for (b,) in con.execute("SELECT body FROM event_log WHERE ticket = ? AND seq < ? AND kind IN ('TICKET_CREATED', 'BODY_CHANGED', 'BODY_CHANGED_IN_FLIGHT') ORDER BY seq DESC", (str(ticket), r[0])):
        h = json.loads(b).get("body_hash")
        if h:
            return h
    return None


NC_OPEN_PRS = "NOT CHECKED: open pull requests not read: file_clash covers stages 2-4 only"
KV_NOT_WIRED = "NOT CHECKED: live KV not wired in this tool, run by the owner"      # kept for the older tests


def queue_rows(con, ticket, head, pickup, data, own, kv=None, head_reader=None):
    """The `queue_rows` fact (None, the old `queue_top` alone, without a queue list or when the ticket is not in it): the facts of the queue rows ahead of `ticket`, each built by gather() itself and given the ticket's pickup and head.
    A row past stage 1 (or already planned in this run, --kv, and passed or truly failed) is left out. A row whose KV key failed to read is a bare {ticket}: every gate of it is NOT CHECKED, so the top is undecided, never a pass and never skipped.
    COST: no GitHub and no network (the tool never calls it); a built row is in-memory work on the input files and the one KV/ledger read (sqlite: a stage read and one busy query per row); the walk is bounded by the rows AHEAD of
    the ticket and stops at the first row that passes its other gates or cannot be read (later rows are never built)."""
    done, failed = (kv.get("passed", ()), kv.get("failed", ())) if kv else ((), ())

    def gone(x):
        if x in done:
            return True
        if x in failed:
            return False
        return (kv_plan.row_stage(kv["rows"].get(x))[0] if kv else stage_of(con, x)) not in (None, 1)

    def build(x):
        if x in failed:
            return {"ticket": x, "head": head, "pickup": pickup}
        return gather(con, x, head, pickup, data, kv=kv, _row=True, **_hr(head_reader))      # row 2146: queue rows get the reader but entry_check never reads for them (_queue_gate False)
    return entry_check.collect_queue_rows(data.get("queue"), ticket, own, build, gone)


def _hr(head_reader):
    """Row 2146: the head_reader as call kwargs only when one was given, so every existing call (and a stand-in that does not know it) stays identical."""
    return {} if head_reader is None else {"head_reader": head_reader}


def row_branch(ticket, kvrow):
    """Row 2146 AP1/AP2: 'row-<ticket>' only when the KV row says its branch exists, else None (branch unset: the entry check is exactly as before).
    The real field: row["gate_results"]["branch_exists"]["result"] == "pass" (written by leave_results via gate_results.pickup_results; a top-level row["branch_exists"] is not written by anything, a literal True is also read).
    LIMIT (row 2146 F6): a KV pass written by an EARLIER pickup is stale when the row went back to stage 1 and the branch was deleted; the reader's read decides (a None from the reader = NOT CHECKED, the row is blocked).
    The head reader is bound to ONE repo (head_source.as_head_reader(runner, repo)): wiring a reader for a multi-repo run needs one reader per repo; the fact `repo` (from --repos) is handed to it in the facts.
    Strict: a string 'true', 1, None, 'false', a fail or not_checked result = not set. The ticket must be digits only."""
    if not (isinstance(ticket, str) and re.fullmatch(r"[0-9]+", ticket) and isinstance(kvrow, dict)):
        return None
    gr = kvrow.get("gate_results")
    be = gr.get("branch_exists") if isinstance(gr, dict) else None
    if isinstance(gr, dict) and "branch_exists" in gr:      # a present gate_results entry decides (a fail / not_checked beats a top-level True)
        return "row-%s" % ticket if isinstance(be, dict) and be.get("result") == "pass" else None
    return "row-%s" % ticket if kvrow.get("branch_exists") is True else None      # the top-level fallback only when gate_results has no branch_exists key




def _not_a_name(row):
    """row 2131: the KV row has an owner that is not a single name (a list, a record, a number): the claim reads as no owner, and says why"""
    o = row.get("owner") if isinstance(row, dict) else None
    if isinstance(o, str):
        return bool(o.strip()) and kv_plan.owner_name(o) is None      # text with a control character, a space inside, a leading '-' or over 64 chars; blank text is no owner
    return bool(o)      # a list, a record, a number: not a name; [] / 0 / false / null are no owner


def gather(con, ticket, head, pickup, data, kv=None, _row=False, head_reader=None):
    """The facts.json of one row. A fact whose input was not given is None: the entry check then fails it as 'not checked'.
    kv (the --kv path) = {"rows": {ticket: KV row}, "top": queue top, "passed": [...], "failed": [...]}: the stages, the busy tickets and the Ready hash come from the rows, no sqlite.
    _row: a queue row ahead of the ticket (queue_rows does not nest)."""
    q, files = data.get("queue"), data.get("files")
    top = None
    if kv:
        top = kv["top"]
    elif isinstance(q, list):
        top = next((str(x) for x in q if stage_of(con, str(x)) in (None, 1)), None)
    claims, deps, bodies, ready = data.get("claims"), data.get("deps"), data.get("bodies"), data.get("ready_hash")
    own = _get(claims, ticket)
    body = _get(bodies, ticket)
    busy = None
    if isinstance(files, dict):
        busy = []
        rows = ([(t, kv_plan.row_stage(r)[0]) for t, r in sorted(kv["rows"].items(), key=lambda x: int(x[0])) if kv_plan.row_stage(r)[0] in (2, 3, 4) and t != ticket] if kv
                else con.execute("SELECT ticket, stage FROM ticket_state WHERE stage IN (2,3,4) AND ticket != ? ORDER BY ticket", (ticket,)))
        for r in rows:
            f = _get(files, r[0])
            if f is None and isinstance(data.get("open_prs"), dict):      # row 2131: no entry in files -> the files of its open pull request
                o = _get(data["open_prs"], r[0])
                f = o.get("files") if isinstance(o, dict) and isinstance(o.get("files"), list) else None
            if f is None:
                busy = None      # a ticket in stages 2-4 whose files are unknown: the clash check cannot be done
                break
            busy.append({"ticket": r[0], "stage": r[1], "files": f})
    extra = {}      # --open-prs not given: no key, the clash check covers stages 2-4 only
    if isinstance(data.get("open_prs"), dict):
        extra["open_pr_files"] = {str(k): v for k, v in data["open_prs"].items() if str(k) != str(ticket) and isinstance(v, dict)}
    if data.get("merged_prs") is not None:      # --merged-prs given: no entry for the ticket = not checked (None); a file that is not a dict ([] or null) = not checked for every ticket; not given: no key, the check is not run
        extra["work_on_main"] = _get(data["merged_prs"], ticket)
    stamp, adds, on_main = _get(data.get("stamps"), ticket), _get(data.get("adds"), ticket), data.get("on_main")
    lint = tests = None
    if isinstance(body, str):
        ok, _n, codes = ready_lint(body)
        lint = {"pass": ok, "codes": codes}
        tests = [m.group(1) for m in (TESTNAME.search(ln) for ln in (section_lines(body) or [])) if m]
    own_eff, note = own, False      # row 2131: [None] is what pickup_inputs writes for a claims-map owner that is not a name; a blank entry ([""]) stays as it is (row 2162: NOT CHECKED, no pick)
    if isinstance(own, list) and own and all(o is None for o in own):
        own_eff, note = [], None in own
    elif own == [] and kv and _not_a_name(kv["rows"].get(ticket)):
        note = True
    already = sorted(set(adds) & set(on_main)) if isinstance(adds, list) and isinstance(on_main, list) else None
    facts = {**extra, "lint": lint, "stamp": stamp, "tests": tests, "already_on_main": already,
            "ticket": ticket, "head": head, "pickup": pickup, "queue_top": top, "depends_on": _get(deps, ticket), "files": _get(files, ticket), "busy": busy,
            "claim": {"owners": own_eff, **({"owner_note": "not a single name"} if note else {})} if own is not None and not (kv and kv_plan.stop_state(kv["rows"].get(ticket)) and isinstance(own, list) and any(isinstance(o, (list, dict)) for o in own)) else None,      # a stopped ticket with a list or a record as owner: the claim is NOT CHECKED, never a traceback
            "five_hash": {"now": five_items_hash(body) if isinstance(body, str) else None,
                          "ready": _get(ready, ticket) or (kv_plan.row_field(kv["rows"].get(ticket), "ready_hash") if kv else ledger_ready_hash(con, ticket))}}
    branch = row_branch(ticket, kv["rows"].get(ticket)) if kv and head_reader is not None else None      # row 2146 (Jarvis): no reader injected (the live tick) = never set, fail-open as today; no KV (sqlite path): no branch fact
    if branch:
        facts["branch"] = branch
        rp = _get(data.get("repos"), ticket)
        if isinstance(rp, str):
            facts["repo"] = rp      # row 2146 F3 (narrowest): the facts carry the ticket's repo, the reader (bound to one repo) can check it
    rows = None if _row else queue_rows(con, ticket, head, pickup, data, dict(facts), kv, head_reader)
    if rows is not None:
        facts["queue_rows"] = rows
    return facts


def queue_line(skipped):
    """The one report line of the queue rows skipped for failing their own gate: 'queue: skipped 1 (file_clash: why); 2 (...)'. None when none was skipped."""
    if not skipped:
        return None
    return "queue: skipped " + "; ".join("%s (%s)" % (s.get("ticket"), ", ".join("%s: %s" % (f.get("check"), f.get("why")) for f in s.get("failing") or [])) for s in skipped)


def queue_lines(rows):
    """'<ticket>: queue: skipped ...' for each report row that skipped queue rows."""
    return ["%s: %s" % (r["ticket"], queue_line(r["queue_skipped"])) for r in rows if r.get("queue_skipped")]


def unread_lines(rows):
    """Row 2200: ONE 'not checked: queue row N skipped, its gates were not read (...)' line per queue row that was skipped because its gates were not read, over all the report rows (no duplicates, in order). The count of them is the plan result's unread_skipped."""
    seen, out = set(), []
    for r in rows:
        chk = r.get("check") if isinstance(r.get("check"), dict) else {}
        for u, ln in zip(chk.get("unread_skipped") or [], chk.get("not_checked_lines") or []):
            if u.get("ticket") not in seen:
                seen.add(u.get("ticket"))
                out.append(ln)
    return out


def one_kv(rows, ticket, head, pickup, data, passed=(), failed=(), head_reader=None):
    """One row of the KV snapshot `rows`: read only. -> the row with the stage, the facts, the entry check and the plan action; nothing is recorded, no branch is ordered."""
    row = {"ticket": ticket}
    r = rows.get(ticket)
    s = kv_plan.row_stage(r)[0]
    check = None
    if s == 1:
        kv = {"rows": rows, "top": kv_plan.queue_top(rows, data.get("queue"), passed, failed), "passed": frozenset(passed), "failed": frozenset(failed)}
        qnote = kv_plan.queue_top_note(rows, data.get("queue"), passed, failed)
        facts = gather(None, ticket, head, pickup, data, kv=kv, **_hr(head_reader))
        row["facts"] = facts
        check = row["check"] = entry_check.entry_check(facts, **_hr(head_reader))
        row["queue_skipped"] = check.get("skipped") or []      # NOT the string key "skipped"; [] when none
    p = kv_plan.plan_row(ticket, r, check, hashes_ok_note=_get(data.get("ready_hash"), ticket))
    gate = kv_plan.stopped_gate(r, _get(data.get("claims"), ticket), pickup.get("actor")) if s in (1, 2) else None
    if gate:      # a stopped ticket is picked or resumed only for its claim lead; no other line changes
        if p["action"] in ("pick", "resume"):
            if not gate["allow"]:
                p = {k: v for k, v in p.items() if k not in ("head", "reason")}
                p.update(action="skip", reason=gate["line"])
        else:
            p["reason"] = "%s; %s" % (p["reason"], gate["line"])
        row["lead_refused"] = bool(gate["refused"] and p["action"] == "skip")
    og = kv_plan.owner_gate(r, _get(data.get("claims"), ticket)) if s == 1 and not gate else None
    if og and p["action"] == "pick":      # row 1940: the claim lead must be the KV row owner; a row without owner is picked with one NOT CHECKED line
        if og["allow"]:
            p = dict(p, not_checked=list(p.get("not_checked") or []) + [og["line"]])
        else:
            p = {k: v for k, v in p.items() if k not in ("head", "reason")}
            p.update(action="skip", reason=og["line"])
    row.update(stage=p["stage"], action=p["action"])
    for k in ("provisional", "not_checked"):
        if k in p:
            row[k] = p[k]
    if s == 1 and not isinstance(data.get("open_prs"), dict):
        row["not_checked"] = list(row.get("not_checked") or []) + [NC_OPEN_PRS]
    if s == 1 and qnote:
        row["not_checked"] = list(row.get("not_checked") or []) + [qnote]
    if p["action"] == "skip":
        row["skipped"] = p["reason"]
    elif p["action"] == "resume":
        row["resumed"] = p["reason"]
        row["head"] = p["head"]
    return row


log = logging.getLogger("pickup_path")


def kv_ledger_failed(kvl):
    """The NOT CHECKED lines of the keys the last kvl.rows() could not read."""
    f = getattr(kvl, "failed_lines", None)
    return list(f()) if callable(f) else []


def kv_pickup(quote, actor="relay", when=None, pr=None, now=None):
    """PURE: the pickup record of the --kv path. A blank quote is refused (ValueError)."""
    now = int(time.time()) if now is None else now
    if not (isinstance(quote, str) and quote.strip()):
        raise ValueError("not checked: --quote is required (the pickup words and time, as relayed)")
    return {"by": "Jarvis", "quote": quote, "actor": actor, "time": when or datetime.datetime.fromtimestamp(now, DUBAI).strftime("%d-%m-%Y %H:%M"), "pr": pr}


def _own_unread(data, t):
    """row 2187: True when an input file that was read has NO entry for ticket t although it should have one (files, deps or bodies: pickup_inputs.py leaves an unreadable Files/Depends section or a missing stored copy out of the file and prints one NOT CHECKED line for that row)."""
    return any(isinstance(data.get(k), dict) and str(t) not in {str(x) for x in data[k]} for k in ("files", "deps", "bodies"))


def _settled(row, own_unread=False):
    """True when a planned row leaves the queue walk of the tickets behind it: it passed its entry check (picked, or refused for the slot limit) or at least one gate other than queue_order truly failed
    (a why that does not start 'not checked: '). A row with only unread gates, a KV key that failed to read or no KV row stays in the walk: the top behind it is NOT CHECKED, never a pass."""
    check = row.get("check")
    if check is None:
        return row.get("stage") is not None      # not at stage 1 (resume, past stage 1): not waiting in the queue; no row at all: unread, stays
    if check.get("result") == "pass":
        return True
    if own_unread and row.get("action") == "skip":      # row 2187: its OWN facts are unreadable: it is skipped alone, the rows behind it are still decided
        return True
    return any(x.get("check") != "queue_order" and not str(x.get("why", "")).lower().startswith("not checked: ") for x in check.get("failing") or [])


def kv_decide(rows, tickets, head, pickup, data, apply=False, limit=None, stopped=(), failed=(), held=None, head_reader=None):
    """PURE (plain dicts in, plain dicts out; no store, no write): rows = {ticket: KV row dict}, data = the loaded input files. -> one result row per ticket in queue order
    (stage, facts, check, action pick/resume/skip, skipped, resumed, head, and the dry-run note when apply is False). A failed, skipped or not checked ticket never blocks the next; a not checked one stays in the queue walk of the tickets behind it (see _settled)."""
    out_rows, passed, npick = [], [], 0
    data, shape_lines, open_unread = shape(data)      # row 2164: a wrong-type input is unread for its ticket, never an abort of the whole run
    for t in kv_plan.order(tickets, data.get("queue"), stopped):
        if held and t in held:      # a held row (controls live): skipped, no move, no order; it leaves the queue walk so the row behind it is not blocked
            out_rows.append({"ticket": t, "stage": kv_plan.row_stage(rows.get(t))[0], "action": "skip", "skipped": "held: " + held[t]})
            passed.append(t)
            continue
        row = one_kv(rows, t, head, pickup, data, tuple(passed), frozenset(str(x) for x in failed), **_hr(head_reader))
        if _settled(row, _own_unread(data, t)):
            passed.append(t)
        if shape_lines:
            row["not_checked"] = list(row.get("not_checked") or []) + shape_lines
        if open_unread and apply and row["action"] == "pick":      # row 2164 AP3: no move while the open-prs fact is unread
            row["action"], row["skipped"] = "skip", "NOT CHECKED: the open-prs input is not wholly readable: the row is not moved"
        if row["action"] == "pick" and kv_plan.over_limit(npick, limit):
            row["action"], row["skipped"] = "skip", "not picked: no free slot (limit %s)" % limit
        elif row["action"] == "pick":
            npick += 1
        if not apply and row["action"] == "pick":
            row["note"] = "dry run: would move KV stage 1 -> 2 and order git.ref.create refs/heads/row-%s on %s" % (t, head[:8])
        elif not apply and row["action"] == "resume":
            row["note"] = "dry run: would order git.ref.create refs/heads/row-%s on %s" % (t, row["head"][:8])
        out_rows.append(row)
    return out_rows


def check_inputs(tickets, head):
    """Row 2044 AP4, AP5: every ticket is digits only and the head is a full lowercase sha, before any row-<ticket> branch or order is built. Raises ValueError (the callers print it as a NOT CHECKED line, rc 2)."""
    for t in tickets:
        if not re.fullmatch(r"[0-9]+", str(t)):
            raise ValueError("ticket %r is not digits only" % str(t)[:40])
    if not (isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head)):
        raise ValueError("head %r is not a full 40-hex sha" % str(head)[:60])


def run_kv(kvl, tickets, head, quote, inputs, actor="relay", when=None, pr=None, now=None, apply=False, client=None, mover=None, limit=None, controls=None, gate_writer=True, commit_reader=None, ancestor_reader=None, head_reader=None):
    """I/O wrapper: the one read is kvl.rows() (keys it could not read come back as NOT CHECKED lines), then kv_run. mover defaults to the guarded KVLedger.move."""
    check_inputs(tickets, head)
    rows = kvl.rows()
    if mover is None:
        mover = lambda t, step, cmd, reason, fields=None: kvl.move(t, step, cmd=cmd, reason=reason, apply=True, fields=fields)      # noqa: E731
    if gate_writer is True:      # #2121: the gate results of the move are left on the row through the guarded writer
        gate_writer = lambda t, results: gate_results.write_gate_results(kvl, t, results, by="pickup-path", cmd="pickup-path", reason="gate results of the pickup move", apply=True)      # noqa: E731
    return kv_run(rows, kv_ledger_failed(kvl), tickets, head, quote, inputs, actor, when, pr, now, apply, client, mover, limit, failed=tuple(getattr(kvl, "failed", None) or ()), controls=controls, gate_writer=gate_writer or None, commit_reader=commit_reader, ancestor_reader=ancestor_reader, **_hr(head_reader))


def leave_results(gate_writer, row, status, branch, repo):
    """#2121: after the branch order (and the move) write the stage 1 results and branch_exists on the KV row. A failed write is a note on the row, never a stop of the move."""
    if gate_writer is None:
        return
    try:
        results = gate_results.pickup_results(row.get("check"), status, branch, repo)
        if row.get("action") == "resume" or row.get("check") is None:      # a resumed row has no entry check this tick: its stage 1 results stay as written, only branch_exists is refreshed
            results = {"branch_exists": results["branch_exists"]}
        res = gate_writer(row["ticket"], results)
        if res and res.get("refused"):
            row["gate_results_note"] = "; ".join(res.get("notes") or [])[:300]
    except Exception as e:
        row["gate_results_note"] = "NOT CHECKED: gate results not written: %s: %s" % (type(e).__name__, str(e)[:200])
        log.warning("gate results for %s: %s", row["ticket"], row["gate_results_note"])


def leave_fail_results(gate_writer, row):
    """A row that FAILED its entry check stays at stage 1: its reason goes on the KV row through the same gate_results writer (the three entry check gates only; no branch_exists, no move)."""
    check = row.get("check")
    if gate_writer is None or row.get("stage") != 1 or not isinstance(check, dict) or check.get("result") != "fail":
        return
    try:
        results = gate_results.pickup_results(check)
        results.pop("branch_exists", None)
        res = gate_writer(row["ticket"], results)
        if res and res.get("refused"):
            row["gate_results_note"] = "; ".join(res.get("notes") or [])[:300]
    except Exception as e:
        row["gate_results_note"] = "NOT CHECKED: gate results not written: %s: %s" % (type(e).__name__, str(e)[:200])
        log.warning("gate results for %s: %s", row["ticket"], row["gate_results_note"])


def kv_run(rows, nc_reads, tickets, head, quote, inputs, actor="relay", when=None, pr=None, now=None, apply=False, client=None, mover=None, limit=None, failed=(), controls=None, gate_writer=None, commit_reader=None, ancestor_reader=None, head_reader=None):
    """The --kv path. mover(ticket, engine step, cmd, reason) does the one guarded move (default: KVLedger.move with apply=True); tests pass a recording one. rows = {ticket: row} as read; the decision is kv_decide (pure). apply False (default): nothing is written. apply True: for a ticket that passes the entry check, ONE guarded stage move 1 -> 2 (KVLedger.move, the one thing the
    sqlite mode records as events: PICKUP_REQUESTED + BUILD_ENTRY_CHECKED), then the branch order through `client` (as in the sqlite mode; None = NOT DONE). A ticket at stage 2 with an entry_head in its row
    gets the branch order only. A failed, skipped or not checked ticket is listed with its reason and the next one goes on."""
    pickup = kv_pickup(quote, actor, when, pr, now)
    data = load_inputs(inputs)
    held, clines = ctl_mod.hold_view(controls, rows, tickets)      # live: the held rows are skipped; shadow: only the WOULD HOLD lines
    out_rows = kv_decide(rows, tickets, head, pickup, data, apply, limit, failed=failed, **_hr(head_reader), **({"held": held} if held else {}))
    for ln in clines:
        log.warning(ln)
    for r in out_rows:
        if r["action"] == "skip" and r.get("skipped"):
            log.warning("skipped %s: %s", r["ticket"], r["skipped"])
    qlines = queue_lines(out_rows)
    for ln in qlines:
        log.warning(ln)
    ulines = unread_lines(out_rows)
    for ln in ulines:
        log.warning(ln)
    stuck = []
    if apply:
        for row in out_rows:
            t, branch = row["ticket"], "row-%s" % row["ticket"]
            if row["action"] == "skip":
                leave_fail_results(gate_writer, row)
            if row["action"] not in ("pick", "resume"):
                continue
            try:
                repo, bh = branch_target(t, row, head, data)
            except ValueError as e:      # no repo or base sha for this ticket: nothing is ordered, nothing is moved
                row["action"], row["skipped"] = "skip", "NOT CHECKED: %s" % e
                log.warning("skipped %s: %s", t, row["skipped"])
                continue
            was_resume = row["action"] == "resume"
            try:
                if row["action"] == "pick":
                    # #2117: the branch is ordered FIRST; the KV move to stage 2 happens only when the order was done or noop (a failed order leaves the row at stage 1)
                    res = order_ref(client, branch, bh, repo)
                    if (res or {}).get("status") not in ("done", "noop"):
                        row["action"], row["note"] = "skip", not_done(client, branch, res, repo, bh, False)
                        row["skipped"] = row["note"]
                        log.warning("skipped %s: %s", t, row["skipped"])
                        leave_results(gate_writer, row, (res or {}).get("status"), branch, repo)
                        continue
                    row["branch"] = branch
                    try:
                        mv = mover(t, 2, "pickup-path", quote, fields={"entry_head": bh})      # #2130: entry_head (the sha the branch was cut on) in the same guarded write
                    except Exception:
                        row["branch_ordered"] = branch
                        raise
                    row["moved"] = {"from": mv["frm"], "to": mv["to"], "applied": mv["applied"], "rev": mv["rev"]}
                    leave_results(gate_writer, row, (res or {}).get("status"), branch, repo)
                else:
                    nc = entry_head_unchecked(commit_reader, repo, bh)      # row 2171 AP1: the sha must be a commit of the TARGET repo before any order
                    if nc:
                        row["action"], row["skipped"] = "skip", nc
                        log.warning("skipped %s: %s", t, nc)
                        continue
                    res = order_ref(client, branch, bh, repo)
                    leave_results(gate_writer, row, (res or {}).get("status"), branch, repo)
                    if (res or {}).get("status") in ("done", "noop"):
                        row["branch"] = branch
                    elif (res or {}).get("status") == "conflict" and commit_reader is not None:      # row 2171 AP2: adopt the branch that is already there, or one NOT CHECKED line
                        nc = adopt_conflict(commit_reader, ancestor_reader, repo, branch, bh, (data.get("heads") or {}).get(repo))
                        if nc:
                            row["action"], row["skipped"] = "skip", nc
                            stuck.append(t)
                            log.warning("skipped %s: %s", t, nc)
                        else:
                            row["branch"] = branch
                    else:
                        row["note"] = not_done(client, branch, res, repo, bh, True)
            except Exception as e:      # NotChecked or a refusal of the guard: this ticket only
                row["action"] = "skip"
                what = "the branch order was not done" if was_resume else "the move was not written"      # row 2154: a resume writes no move
                row["skipped"] = "%s: %s: %s%s" % ("NOT CHECKED" if isinstance(e, kv_ledger.NotChecked) else "REFUSED", what, str(e)[:200],
                                                   "; the branch %s WAS created" % branch if row.get("branch_ordered") else "")
                log.warning("skipped %s: %s", t, row["skipped"])
    return {"head": head, "submitted": bool(apply), "applied": bool(apply), "rows": out_rows, "skipped": ["skipped %s: %s" % (r["ticket"], r["skipped"]) for r in out_rows if r["action"] == "skip" and r.get("skipped")], "queue_lines": qlines, "unread_skipped": len(ulines), "unread_lines": ulines, "not_checked_reads": nc_reads, **({"control_lines": clines} if clines else {}), **({"stuck_lines": ["stuck rows: " + ", ".join(stuck)]} if stuck else {})}


HEX40 = re.compile(r"[0-9a-f]{40}")


def branch_target(ticket, row, head, data):
    """-> (repo, base sha) for the branch order of one ticket. Without the --repos input: (None, head or the stage-2 entry head), the old one-repo path. With it (#2117): the repo of the ticket and
    the main sha of THAT repo from --heads; a ticket with no repo or no full sha is ValueError (said NOT CHECKED, nothing ordered). A resumed row keeps the entry head saved in its KV row."""
    repos = data.get("repos")
    if repos is None:      # row 2171 AP3: no default repo; a run without the repos input orders nothing
        raise ValueError("no repos input: the target repo of ticket %s is not known, nothing is ordered (no default repo)" % ticket)
    repo = repos.get(str(ticket)) if isinstance(repos, dict) else None
    if not (isinstance(repo, str) and repo.strip()):
        raise ValueError("no repo for ticket %s in the repos input" % ticket)
    if row["action"] == "resume":
        return repo, row["head"]
    sha = (data.get("heads") or {}).get(repo) if isinstance(data.get("heads"), dict) else None
    if not (isinstance(sha, str) and HEX40.fullmatch(sha)):
        raise ValueError("no full main sha for repo %s in the heads input (ticket %s)" % (repo, ticket))
    return repo, sha


def entry_head_unchecked(commit_reader, repo, sha):
    """row 2171 AP1: None when sha is a commit of `repo` (commit_reader(repo, ref) -> the Dum-E reply of commit.get; None reader = no check, the old path), else the one NOT CHECKED line naming repo and sha."""
    if commit_reader is None:
        return None
    if not (isinstance(sha, str) and len(sha) == 40 and all(c in "0123456789abcdef" for c in sha)):      # row 2204 AP5: a hostile or malformed sha is never sent to the reader
        return "NOT CHECKED: entry_head %r is not a 40-hex sha: no order was sent" % (str(sha)[:60],)
    try:
        res = commit_reader(repo, sha)
    except Exception as e:
        return "NOT CHECKED: entry_head %s in %s was not read (%s): no order was sent" % (sha, repo, type(e).__name__)
    d = res.get("detail") if isinstance(res, dict) else None
    if isinstance(res, dict) and res.get("status") == "done" and isinstance(d, dict) and d.get("sha") == sha:
        return None
    return "NOT CHECKED: entry_head %s is not a commit of %s (Dum-E answered %r): no order was sent" % (sha, repo, res.get("status") if isinstance(res, dict) else None)


def adopt_conflict(commit_reader, ancestor_reader, repo, branch, entry_head, main_sha):
    """row 2171 AP2: a conflict on a resume order. None = adopt (the branch head equals entry_head, or ancestor_reader(repo, main_sha, head) says it descends from main); else the one NOT CHECKED line."""
    try:
        res = commit_reader(repo, branch)
        d = res.get("detail") if isinstance(res, dict) else None
        bhead = d.get("sha") if res.get("status") == "done" and isinstance(d, dict) else None
    except Exception:
        bhead = None
    if not (isinstance(bhead, str) and HEX40.fullmatch(bhead)):
        return "NOT CHECKED: Dum-E answered conflict for %s in %s and its head was not read: a person decides" % (branch, repo)
    if bhead == entry_head:
        return None
    desc = None
    if callable(ancestor_reader) and isinstance(main_sha, str):
        try:
            desc = ancestor_reader(repo, main_sha, bhead)
        except Exception:
            desc = None
    if desc is True:
        return None
    return "NOT CHECKED: Dum-E answered conflict for %s in %s: head %s is not entry_head %s and %s: a person decides" % (
        branch, repo, bhead[:8], entry_head[:8], "does not descend from main" if desc is False else "its descent from main was not read")


KEY_BAD = re.compile(r"[^A-Za-z0-9\-_.:]")
KEY_MAX = 120      # Dum-E: a request key is letters, digits and - _ . : only, at most 120 characters (dume_queue.validate)


def request_key(repo, branch, sha):
    """the Dum-E request key of one branch order: pickup:<repo>:<branch>:<sha12>. Every character outside letters, digits and - _ . : becomes _ (the repo
    insyncalan/bifrost-2.0 holds a slash; clark-plan #2119); the clark repo `code` gives the old string unchanged. The same inputs give the same key; two repos
    that differ only in a character that becomes _ stay apart through a short hash of the repo name; over 120 characters the repo part is cut and the hash kept."""
    r = KEY_BAD.sub("_", repo)
    tail = ":%s:%s" % (KEY_BAD.sub("_", branch), sha[:12])
    if r != repo or len("pickup:" + r + tail) > KEY_MAX:
        h = hashlib.sha256(repo.encode()).hexdigest()[:8]
        room = KEY_MAX - len("pickup:") - len(tail) - len(h) - 1
        r = r[:max(room, 0)] + "-" + h
    return ("pickup:" + r + tail)[:KEY_MAX]


def order_ref(client, branch, sha, repo):
    """the one git.ref.create order (None client = not wired). repo None = the client's default repo (kept for the sqlite mode; the --kv path no longer gets here without a repo, row 2171)."""
    if client is None:
        return None
    payload, key = {"ref": "refs/heads/" + branch, "sha": sha}, "pickup:%s:%s" % (branch, sha[:12])
    if repo is None:
        return client("git.ref.create", payload, key)
    return client("git.ref.create", payload, request_key(repo, branch, sha), repo=repo)


def not_done(client, branch, res, repo, sha, resume):
    """the NOT DONE line of a branch order Dum-E did not answer done or noop: the answer and its reason, and what stays (a conflict = the ref exists at another sha; Dum-E never moves or deletes a ref)."""
    st = (res or {}).get("status")
    why = ((res or {}).get("detail") or {}).get("err") if isinstance((res or {}).get("detail"), dict) else None
    head = "NOT DONE: Dum-E %s for %s%s on %s" % ("is not wired" if client is None else "answered %r" % st, branch, " in %s" % repo if repo else "", sha[:8])
    if why:
        head += " (%s)" % str(why)[:160]
    if st == "conflict":
        head += "; the ref exists at another sha, Dum-E never moves or deletes a ref: a person decides"
    return head + ("; a re-run orders the branch only (same key)" if resume else "; the row stays at stage 1, no move was written")


def kv_exit(out):
    """2 when nothing was picked or resumed (every row skipped), a read failed, or any row has something not checked (a missing row or field, a refused move), else 1 when a row failed, was skipped or a branch is NOT DONE, else 0."""
    rows = out["rows"]
    if out.get("not_checked_reads") or (rows and all(r.get("action") == "skip" for r in rows)):
        return 2
    if any("REFUSED" in r.get("skipped", "") for r in rows):
        return 2
    if any([l for l in r.get("not_checked") or [] if l != kv_plan.NC_OWNER] or "not checked" in r.get("skipped", "") or "NOT CHECKED" in r.get("skipped", "") for r in rows):
        return 2
    return 0 if all((r.get("check", {}).get("result") == "pass" or "resumed" in r) and not r.get("lead_refused") and "NOT DONE" not in r.get("note", "") for r in rows) else 1


def _env(ticket, sid, ev, actor, role, ts):
    return {"ticket": ticket, "source": SOURCE, "source_id": "%s:%s" % (ev["type"], sid), "event": ev, "actor": actor, "role": role, "ts": ts}


def _sub(con, env, now, writer=ledger.DEFAULT_WRITER):      # row 2041: the PICKUP_REQUESTED step is Jarvis's own words, so it goes in as the Jarvis writer
    got = ledger.submit(con, env, now=now, writer=writer)
    if got["status"] == "rejected":
        raise ValueError("the ledger rejected %s: %s" % (env["event"]["type"], got["reason"]))
    return got


def one(con, ticket, head, pickup, data, ts, apply, client, head_reader=None):
    """One row through the path on `con`. apply False: no Dum-E call (the branch event is recorded on the copy only)."""
    row = {"ticket": ticket}
    s = stage_of(con, ticket)
    if s == 2:
        kinds = _kinds(con, ticket)
        if "BRANCH_CREATED" in kinds:
            row.update(skipped="done", stage=2)
            return row
        r = con.execute("SELECT head FROM event_log WHERE ticket = ? AND kind = 'BUILD_ENTRY_CHECKED' ORDER BY seq DESC LIMIT 1", (ticket,)).fetchone()
        if not r or not r[0]:
            row.update(skipped="stage 2, no passed entry check with a head: not checked", stage=2)
            return row
        row["resumed"] = "branch order only: the pickup and the entry check are already recorded"
        return order_branch(con, ticket, r[0], apply, client, ts, "%s:%s:%s" % (ticket, r[0][:8], ts), row)
    if s != 1:
        row.update(skipped="stage %s, not 1" % (s,), stage=s)
        return row
    facts = gather(con, ticket, head, pickup, data, **_hr(head_reader))
    row["facts"] = facts
    sid = "%s:%s:%s" % (ticket, head[:8], ts)
    pk_ev = {"type": "PICKUP_REQUESTED", "by": pickup["by"], "quote": pickup["quote"], "actor": pickup["actor"], "time": pickup["time"], "pr": pickup["pr"],
             "evidence": {"by": pickup["by"], "quote": pickup["quote"], "actor": pickup["actor"], "time": pickup["time"]}}
    _sub(con, _env(ticket, sid, pk_ev, ACTOR, "Jarvis", ts), ts, writer="Jarvis")
    got = entry_check.entry_check(facts, **_hr(head_reader))
    row["check"] = got
    row["queue_skipped"] = got.get("skipped") or []
    _sub(con, _env(ticket, sid, entry_check.build_event(got), DUME_ACTOR, "Dum-E", ts + 1), ts + 1)
    row["stage"] = stage_of(con, ticket)
    if got["result"] != "pass":
        return row
    return order_branch(con, ticket, head, apply, client, ts + 2, sid, row)


def order_branch(con, ticket, head, apply, client, ts, sid, row):
    """Order the branch row-<ticket> from `head` through Dum-E and record BRANCH_CREATED only when Dum-E answers done or noop. The key is fixed by branch and head, so a repeat is one request."""
    branch = "row-%s" % ticket
    row["branch"] = branch
    if not apply:
        row["note"] = "dry run: would order git.ref.create refs/heads/%s on %s" % (branch, head[:8])
    else:
        res = None
        if client is not None:
            res = client("git.ref.create", {"ref": "refs/heads/" + branch, "sha": head}, "pickup:%s:%s" % (branch, head[:12]))
        if (res or {}).get("status") not in ("done", "noop"):
            row["note"] = "NOT DONE: Dum-E %s for %s; BRANCH_CREATED not recorded, the ticket stays at stage 2; a re-run orders the branch only (same key)" % (
                "is not wired" if client is None else "answered %r" % (res or {}).get("status"), branch)
            return row
    _sub(con, _env(ticket, sid, {"type": "BRANCH_CREATED", "branch": branch, "head": head, "evidence": {"branch": branch, "head": head}}, DUME_ACTOR, "Dum-E", ts), ts)
    row["stage"] = stage_of(con, ticket)
    return row


def _kinds(con, ticket):
    return [r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (ticket,))]


def _dume_readers():
    """row 2171: the Dum-E READ side of the resume check: (commit_reader(repo, ref) through commit.get, ancestor_reader None: Dum-E has no compare op, so a conflict is adopted only when the branch head equals entry_head).
    When dume_client cannot be imported the reader raises, so a resume is NOT CHECKED (never unchecked)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tower"))
        import dume_client
        from bifrost import head_source
        return head_source.dume_reader(dume_client.send, requester="pickup_path"), None
    except Exception as e:
        def unreadable(repo, ref, _e=e):
            raise RuntimeError("Dum-E reader not available: %s" % type(_e).__name__)
        return unreadable, None


def _dume_client():
    """The Dum-E write side (engine/tower/dume_client.py). No switch gate: the branch order runs on a pass under --submit. None only when the client cannot be imported (NOT DONE, no direct gh)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tower"))
        import dume_client
        return lambda op, payload, key, repo="code": dume_client.send(op, repo, "", payload, "pickup_path", key, reason="pickup", wait=60)
    except Exception:
        return None


def run(path, tickets, head, quote, inputs, submit=False, now=None, client=None, actor="relay", when=None, pr=None, head_reader=None):
    check_inputs(tickets, head)
    now = int(time.time()) if now is None else now
    if not (isinstance(quote, str) and quote.strip()):
        raise ValueError("not checked: --quote is required (the pickup words and time, as relayed)")
    pickup = {"by": "Jarvis", "quote": quote, "actor": actor, "time": when or datetime.datetime.fromtimestamp(now, DUBAI).strftime("%d-%m-%Y %H:%M"), "pr": pr}
    data = load_inputs(inputs)

    def go(p, apply):
        con = db.migrate(db.connect(p))
        try:
            return [one(con, t, head, pickup, data, now + 10 * i, apply, client, **_hr(head_reader)) for i, t in enumerate(tickets)]
        finally:
            con.close()
    if submit:
        rows = go(path, True)
    else:
        with tempfile.TemporaryDirectory() as d:
            copy = os.path.join(d, "copy.db")
            shutil.copyfile(path, copy)
            rows = go(copy, False)
    return {"head": head, "submitted": bool(submit), "rows": rows, "queue_lines": queue_lines(rows), "unread_skipped": len(unread_lines(rows)), "unread_lines": unread_lines(rows)}


def moves_made(out):
    """row 2175. The moves a result already holds, one text per move (ticket and stage move); never raises."""
    try:
        if "applied" in out:      # --kv: a row's `moved` is the one guarded write
            return ["ticket %s: stage %s -> %s%s" % (r.get("ticket"), r["moved"].get("from"), r["moved"].get("to"), "" if r["moved"].get("applied") else " (not applied)") for r in out.get("rows") or [] if isinstance(r.get("moved"), dict)]
        return ["ticket %s: pickup written, stage %s" % (r.get("ticket"), r.get("stage")) for r in out.get("rows") or []] if out.get("submitted") else []
    except Exception:      # noqa: BLE001  (an unreadable result is said so, never "no moves")
        return None


def emit(out):
    """row 2175. Print the result as JSON; True when printed. A print error (RecursionError on a deep result, TypeError ...) prints ONE NOT CHECKED line that lists the moves already made, and the caller exits 2."""
    try:
        text = json.dumps(out, indent=1, sort_keys=True)
    except (RecursionError, MemoryError, ValueError, TypeError) as e:
        mv = moves_made(out)
        print("NOT CHECKED: the result could not be printed (%s); moves already made: %s" % (type(e).__name__, "NOT CHECKED which" if mv is None else "; ".join(mv) if mv else "no moves"))
        return False
    print(text)
    return True


def main_kv(a):
    """--kv: the live KV through kv_ledger.open_live; a NotChecked prints its one line and exits 2 (no fallback to --db)."""
    from bifrost import kv_ledger
    if a.db or a.submit:
        print("not checked: --kv takes no --db and no --submit (use --apply)", file=sys.stderr)
        return 2
    ctl = ctl_mod.controls_dir(a.controls, os.environ, os.path.expanduser("~"))
    verdict, lines = ctl_mod.pause_view(ctl, "pickup")
    for ln in lines:
        print(ln, file=sys.stderr if verdict == "run" else sys.stdout)
    if verdict != "run":      # a paused pickup (or a pause that cannot be read): nothing is opened, moved or ordered
        return 0 if verdict == "paused" else 2
    from build_results import live_head_reader, load_repos      # row 2333: the one live reader (read only, Dum-E commit.get), imported here as kv_ledger is
    head_reader = live_head_reader(repos=load_repos(a.repos)) if a.repos else live_head_reader()
    try:
        kvl = kv_ledger.open_live(by="pickup-path")
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    try:
        head = a.head or subprocess.run(["git", "-C", a.repo, "rev-parse", "origin/main"], capture_output=True, text=True, check=True).stdout.strip()
        out = run_kv(kvl, a.tickets, head, a.quote, {k: getattr(a, k) for k in INPUTS}, actor=a.actor, when=a.when, apply=a.apply, client=_dume_client() if a.apply else None, controls=ctl, head_reader=head_reader,
                     **dict(zip(("commit_reader", "ancestor_reader"), _dume_readers() if a.apply else (None, None))))
    except (OSError, ValueError, kv_ledger.NotChecked, EngineError, subprocess.CalledProcessError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    finally:
        kvl.close()
    if not emit(out):
        return 2
    return kv_exit(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tickets", nargs="+")
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; tower python only; read only unless --apply")
    ap.add_argument("--controls", help="with --kv: the controls folder (default env BIFROST_CONTROLS_DIR, else ~/wo/state/bifrost-controls); with controls.live a held row is skipped and pickup.pause stops the run")
    ap.add_argument("--apply", action="store_true", help="with --kv: write ONE guarded stage move per passing ticket and order the branch (default: dry)")
    ap.add_argument("--repo", default=".", help="the checkout whose origin/main is the head")
    ap.add_argument("--head", help="full main sha; default git rev-parse origin/main in --repo")
    ap.add_argument("--quote", help="the pickup words and time as relayed (required)")
    ap.add_argument("--actor", default="relay")
    ap.add_argument("--time", dest="when")
    ap.add_argument("--submit", action="store_true", help="write to the ledger and order the branch (default: dry run)")
    for k in INPUTS:
        ap.add_argument("--" + k.replace("_", "-"), dest=k)
    a = ap.parse_args(argv)
    if a.kv:
        return main_kv(a)
    if not a.db:
        print("not checked: --db is required", file=sys.stderr)
        return 2
    try:
        head = a.head or subprocess.run(["git", "-C", a.repo, "rev-parse", "origin/main"], capture_output=True, text=True, check=True).stdout.strip()
        out = run(a.db, a.tickets, head, a.quote, {k: getattr(a, k) for k in INPUTS}, submit=a.submit, client=_dume_client() if a.submit else None, actor=a.actor, when=a.when)
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict, subprocess.CalledProcessError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    if not emit(out):
        return 2
    return 0 if all((r.get("check", {}).get("result") == "pass" or "resumed" in r or r.get("skipped") == "done") and "NOT DONE" not in r.get("note", "") for r in out["rows"]) else 1


if __name__ == "__main__":
    sys.exit(main())
