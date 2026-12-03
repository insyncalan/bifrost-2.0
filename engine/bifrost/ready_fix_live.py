"""Row 1884, piece c: the live wiring of the ready fixer. It builds the REAL adapters for ready_fix.fix_ticket around an injected Dum-E client and injected KV handles, and gives ready_driver.drive one entry point (Live.fix).
LIVE, NO SHADOW (by order): the fix writes. Safety = the lint decides, the compare-and-set, 2 retries then a job to the lead, stage 0-1 only, and a kill switch read at every sweep.
KILL SWITCH: env BIFROST_READY_FIX_LIVE = 0 / off / false / no / stop turns the fix off (then drive sends the one job to the lead, as before); a config dict key ready_fix_live, when PRESENT, keeps it on only for True or the text on / 1 / true / yes (any other value is OFF). Default ON only when the key is absent.

NOTE FOR READERS OF ready_fix.fix_ticket: piece a treats ONLY a literal False or a raise as a failed keep / restamp / escalate, and ONLY a literal True as a written body. A keep that returns 0 or None counts as KEPT there.
So every adapter here returns a strict bool (True or False) and never raises, never 0 / None / a revision number.

Injected handles (nothing here opens a store, a socket or a file):
  dume    send(op, repo, target, payload, requester, key, reason="", wait=90) -> dict with "status" done|noop on success (same shape as tower dume_client.send); never raises
  hist    a KVLedger-like handle on the ISSUEBODY bucket: get(key) -> (dict, rev)|None (raises on a failed read), .guard, .b, .by, .log_path, ._run (see kv_ledger.KVLedger)
  items   the same kind of handle on the ITEMS bucket (the ticket rows)
Every KV write goes through hist.guard.write / items.guard.write (the guarded path), mode create (history) or update with last=rev (the row): never sqlite, never a second ledger.

Keys in the ISSUEBODY bucket:
  history.<ticket>.<old_sha>   {ticket, old_sha, body, at, by, reason}: the full old body, created BEFORE the edit is sent (a repeat of the same body is a no-op)
  history.<ticket>.<old_sha>.<new_sha>   {ticket, old_sha, body, new_sha, try, at, by, reason}: the row of one write with its try number (1 = first try, 2 and 3 = retries), created BEFORE the edit is sent
  wrote.<ticket>.<new_sha>     {ticket, new_sha, old_sha, at, by}: created BEFORE the edit is sent; it is the proof that the fixer wrote that exact body.
The resume guard: a lint-clean body with a stale or missing stamp is restamped ONLY when wrote.<ticket>.<sha of the body now> exists. Any other body (a human edit after the fix) is NOT restamped: the one job to the lead goes out.
sha = sha256 of the FULL body with CRLF turned into LF (the compare-and-set token Dum-E compares with the live GitHub body).

DUM-E REAL SHAPE (read in the tower code by the coordinator, not re-read here): op "issue.body.edit", payload {"body": <new body>} ONLY. No expected sha, no compare-and-set, no STALE code. Dum-E answers noop when the body is already equal, else it PATCHes the body; the reply status is one of done | noop | failed | conflict | dry_run | held.
The requester passed in must be one the op already allows (the tower reports one is; no rule to add). The exact call built here: dume("issue.body.edit", "plan", str(ticket), {"body": new_body_with_LF}, requester, poller.dume_key("ready-fix", ticket, old_sha, new_sha), "ready fix: template repair", wait=wait); the send signature is the one of engine/tower/dume_client.send (the tower copy of that file was not readable on this box: NOT CHECKED against it).
THE COMPARE-AND-SET IS OURS: `fresh_body(ticket) -> str|None` is injected (the tower caller supplies the read of the CURRENT GitHub body; no op is invented here). The intended source is Dum-E issue.get (repo clark-plan, target the ticket number: its reply holds _data[N].body, read by dume_consumer.py fetch_issue_full); fresh_body must return that body TEXT (a str, not the whole reply: a dict or anything else is NOT CHECKED, 0 sends). The check uses OUR sha256 of that text (CRLF->LF), never the body_sha Dum-E returns (its algorithm is unknown). The requester is passed in (the tower reports one that is already allowed); no name is hard-coded.
LINE ENDINGS: a body GitHub holds with CRLF is rewritten as LF for the WHOLE body (every line, also those outside the five items), and history.<ticket>.<old_sha> keeps the LF form of the old body, not the CRLF bytes. The lead should know. Just before the send it is read and sha256(CRLF->LF) must equal the sha the lint ran on, else 0 sends and the state is refused (a person edited since). After a done or a noop it is read again and must equal the new body, else NOT CHECKED and no restamp.
UNAVOIDABLE WINDOW: between our pre-send check and Dum-E's PATCH a person may still edit the body; GitHub has no If-Match on issue bodies and the op takes no sha. The post-edit read only detects that the stored body is not ours; it cannot undo the PATCH (the old body stays in history.<ticket>.<old_sha> for a rollback).
Success = status done or noop AND the post-edit read; conflict = refused; failed / dry_run / held / anything else = NOT CHECKED (one job to the lead, no restamp).
The restamp writes the KV row field ready_hash (guarded, compare-and-set on the row revision); no other stamp writer exists in this repo. NOT CHECKED: that this is the REVIEW stamp the board lint reads (open question 5 of the row).
Who calls it: nothing in this repo runs ready_driver.drive (the sweep runner only reports rungs; the writer of the job lives on the tower). Documented call: ready_driver.drive(tickets, now, live=True, send=send, move=move, open_jobs=open_jobs, fix=Live(...).fix)."""
import hashlib
import os
import re

from . import kv_ledger, poller, ready, ready_fix, ready_fixer, ready_driver
from .linear_re import Numbered

ENV = "BIFROST_READY_FIX_LIVE"
OFF = ("0", "off", "false", "no", "stop")
ON = ("on", "1", "true", "yes")
OP = "issue.body.edit"
FIXABLE = ("READY_LINT", "STAMP_STALE", "STAMP_NONE", "HASH_DIFFERS")
DUME_OK = ("done", "noop")
# AP7 texts (approved wording of the row). A code that names a fact only the ticket owner can supply (no size, a case without a test name, a wrong number of cases) gives the NOT CHECKED text; every other code gives the FAILED text.
MISSING_FACT = {"SIZE": "no valid size", "RISK": "no valid risk", "CASE_TEST": "no test name for a case", "CASES_COUNT": "the number of test cases is not allowed"}
FAILED_TEXT = ("READY FIX FAILED: ticket %s body still fails the Ready template after 1 try and 2 retries. Failing codes: %s. "
               "The body was left as the last lint-clean version (or unchanged). Nothing was invented. The ticket needs a human edit; it stays in Backlog. Original body kept (sha %s).")
CASE_NUM = Numbered(r"^(\d+)[.)]\s+(.*\S)$", False, False, False)
UNCHECKED_TEXT = "READY FIX NOT CHECKED: ticket %s: %s. Needs the owner to supply it."


def unnamed_cases(body):
    """The numbers of the test cases of the body that have no test name, in order (the number each case line starts with)."""
    lines = ready.section_lines(body) or []
    start = next((i for i, ln in enumerate(lines) if re.match(r"^[#*_\s]*test cases", ln, re.I)), len(lines))
    cases = [m for m in map(CASE_NUM.match, lines[start:]) if m]
    return [m.group(1) for m in cases if not ready.NAMED.search(m.group(2))]


def escalation_text(ticket, codes, last_body_sha, body=None):
    """The one note text: NOT CHECKED when any code is in MISSING_FACT (the facts are named, in code order), else FAILED with the codes joined by a comma; sha = the first 8 characters of the body sha. With the body, CASE_TEST names each case without a test name by its number."""
    codes = [str(c) for c in codes]
    miss = []
    for c in codes:
        if c == "CASE_TEST" and isinstance(body, str) and unnamed_cases(body):
            miss += ["no test name for case %s" % n for n in unnamed_cases(body)]
        elif c in MISSING_FACT:
            miss.append(MISSING_FACT[c])
    if miss:
        return UNCHECKED_TEXT % (ticket, "; ".join(miss))
    return FAILED_TEXT % (ticket, ", ".join(codes), str(last_body_sha)[:8])


def live_enabled(env=None, config=None):
    """Read at every sweep. False when the env value or the config key says off; True otherwise (default ON)."""
    env = os.environ if env is None else env
    if str(env.get(ENV, "")).strip().lower() in OFF:
        return False
    if isinstance(config, dict) and "ready_fix_live" in config:      # a key that is present must say ON in one of these forms; anything else is OFF
        v = config["ready_fix_live"]
        return v is True or (isinstance(v, str) and v.strip().casefold() in ON)
    return True


def written(r):
    """A guard write counts as written only for the literal True or a whole revision >= 1 (a bool other than True, 0, '', None, a negative number, any other type = not written)."""
    return r is True or (isinstance(r, int) and not isinstance(r, bool) and r >= 1)


def norm(body):
    return body.replace("\r\n", "\n")


def body_sha(body):
    return hashlib.sha256(norm(body).encode()).hexdigest()


class Adapters:
    def __init__(self, dume, hist, items, by, now, requester=None, wait=90, fresh_body=None):
        self.fresh_body = fresh_body
        self.dume, self.hist, self.items, self.by, self.now = dume, hist, items, by, now
        self.requester, self.wait = requester or by, wait
        self.write_reason = None          # "stale" | "not_checked" | None: why the last write_body returned False
        self.write_note = ""
        self.edits_sent = 0

    def _at(self):
        return int(self.now() if callable(self.now) else self.now)

    def _create(self, key, rec, same, cmd, reason):
        """create-once through the guard. True when the record is there (written now, or already there with the same content); False otherwise (never raises)."""
        try:
            got = self.hist.get(key)
            if got is not None:
                return same(got[0])
            r = self.hist._run(self.hist.guard.write(self.hist.b, key, rec, by=self.hist.by, cmd=cmd, mode="create", reason=reason, log_path=self.hist.log_path))
            return written(r)
        except Exception:
            return False

    def keep(self, ticket, old_body, old_sha, new_sha=None, try_no=None):
        if not isinstance(old_body, str) or old_sha != body_sha(old_body):
            return False
        if new_sha is not None or try_no is not None:      # the row of one write: old sha, old body, new sha, try number, time
            if not (isinstance(new_sha, str) and new_sha) or not (isinstance(try_no, int) and not isinstance(try_no, bool) and try_no >= 1):
                return False
            rec = {"ticket": str(ticket), "old_sha": old_sha, "body": norm(old_body), "new_sha": new_sha, "try": try_no, "at": self._at(), "by": self.by, "reason": "ready fix: original body kept before the edit, try %d" % try_no}
            return self._create("history.%s.%s.%s" % (ticket, old_sha, new_sha), rec, lambda d: isinstance(d, dict) and d.get("body") == norm(old_body) and d.get("try") == try_no, "ready_fix.keep", rec["reason"]) is True
        rec = {"ticket": str(ticket), "old_sha": old_sha, "body": norm(old_body), "at": self._at(), "by": self.by, "reason": "ready fix: original body kept before the edit"}
        return self._create("history.%s.%s" % (ticket, old_sha), rec, lambda d: isinstance(d, dict) and d.get("body") == norm(old_body), "ready_fix.keep", rec["reason"]) is True

    def _stage_ok(self, ticket):
        got = self.items.get(ticket)
        if got is None:
            return False, None
        st = kv_ledger.row_engine_stage(got[0], ticket)[0]
        return st in ready_fix.STAGES, got

    def write_body(self, ticket, new_body, expected_sha=None):
        """True only when the body was sent, Dum-E said done or noop, AND a fresh read shows the new body. False otherwise; self.write_reason says stale (a human edit or a conflict) or not_checked."""
        self.write_reason, self.write_note = "not_checked", ""
        try:
            if not isinstance(new_body, str) or not isinstance(expected_sha, str) or not expected_sha:
                self.write_note = "no new body or no expected sha"
                return False
            if not callable(self.fresh_body):
                self.write_note = "no fresh_body reader: the compare-and-set cannot be done, no edit sent"
                return False
            ok, _row = self._stage_ok(ticket)
            if not ok:
                self.write_note = "the ticket row is not at stage 0-1 (or not read): no edit sent"
                return False
            nsha = body_sha(new_body)
            cur = self.fresh_body(ticket)
            if not isinstance(cur, str):
                self.write_note = "the current body was not read: no edit sent"
                return False
            if body_sha(cur) != expected_sha:
                self.write_reason, self.write_note = "stale", "the body changed since the lint ran: no edit sent"
                return False
            rec = {"ticket": str(ticket), "new_sha": nsha, "old_sha": expected_sha, "at": self._at(), "by": self.by}
            if not self._create("wrote.%s.%s" % (ticket, nsha), rec, lambda d: isinstance(d, dict) and d.get("new_sha") == nsha, "ready_fix.wrote", "ready fix: the fixer is about to write this body"):
                self.write_note = "the wrote record was not saved: no edit sent"
                return False
            key = poller.dume_key("ready-fix", ticket, expected_sha, nsha)
            self.edits_sent += 1
            res = self.dume(OP, "plan", str(ticket), {"body": norm(new_body)}, self.requester, key, "ready fix: template repair", wait=self.wait)
            if not self._reply(res):
                return False
            after = self.fresh_body(ticket)
            if not isinstance(after, str) or body_sha(after) != nsha:
                self.write_note = "after the edit the current body is not the new body (or was not read): not checked"
                return False
        except Exception as e:
            self.write_note = "%s: %s" % (type(e).__name__, str(e)[:100])
            return False
        self.write_reason = None
        return True

    def _reply(self, res):
        """Dum-E answers status done | noop | failed | conflict | dry_run | held. Only done and noop count; conflict = refused (stale); anything else = not checked."""
        if not isinstance(res, dict):
            self.write_note = "Dum-E gave no reply"
            return False
        st = res.get("status")
        if st in DUME_OK:
            return True
        if st == "conflict":
            self.write_reason = "stale"
        self.write_note = "Dum-E did not write it: status %s" % str(st)[:30]
        return False

    def restamp(self, ticket, new_hash):
        try:
            ok, got = self._stage_ok(ticket)
            if not ok or not isinstance(new_hash, str) or not new_hash:
                return False
            row, rev = got
            if row.get("ready_hash") == new_hash:
                return True
            new = dict(row, ready_hash=new_hash)
            r = self.items._run(self.items.guard.write(self.items.b, str(ticket), new, by=self.items.by, cmd="ready_fix.restamp", mode="update", last=rev, old=row, reason="ready fix: restamp on the fixed body", log_path=self.items.log_path))
            return written(r)
        except Exception:
            return False

    def escalate(self, ticket, lead, reasons, send, note=""):
        """The existing one job to the lead (ready_driver KIND). True when the send did not raise."""
        if not (isinstance(lead, str) and lead.strip()):
            return False
        try:
            send({"ticket": ticket, "lead": lead, "kind": ready_driver.KIND, "reasons": list(reasons), "codes": list(reasons), "note": note})
            return True
        except Exception:
            return False

    def escalate_note(self, ticket, reasons, last_body_sha, notify, body=None):
        """AP7: notify(ticket, text) -> the dict of notifier.escalate_ready_fix (the caller binds con, sender and now). True only when no recipient is pending and the status is sent or duplicate; anything else, or a raise, is False (the escalation is tried again next sweep)."""
        try:
            r = notify(ticket, escalation_text(ticket, reasons, last_body_sha, body))
            return isinstance(r, dict) and r.get("status") in ("sent", "duplicate") and not r.get("pending")
        except Exception:
            return False

    def wrote(self, ticket, sha):
        try:
            got = self.hist.get("wrote.%s.%s" % (ticket, sha))
            return got is not None and isinstance(got[0], dict) and got[0].get("new_sha") == sha
        except Exception:
            return False


class Live:
    """live = Live(dume, hist, items, by, now, fresh_body=reader); drive(..., fix=live.fix). live.state = {ticket: store} is the caller's to keep between sweeps (escalated_sha); live.ad has the adapters."""

    def __init__(self, dume, hist, items, by, now, state=None, requester=None, wait=90, fresh_body=None, notify=None):
        self.notify = notify          # None = the one job to the lead (as before); else notify(ticket, text) -> escalate_ready_fix result
        self.ad = Adapters(dume, hist, items, by, now, requester, wait, fresh_body)
        self.state = state if state is not None else {}
        self.by, self.now = by, now

    def fix(self, ticket, t, job, send):
        """-> {"outcome": "fixed"|"restamped"|"escalated"|"job"|"skipped", "state", "tries", "notes"}. "job" = not handled: the caller sends its one job to the lead as before. Never raises."""
        out = {"outcome": "job", "state": None, "tries": 0, "notes": []}
        ad = self.ad
        ad.write_reason, ad.write_note = None, ""
        try:
            stage, body, lead = t.get("stage"), t.get("body"), t.get("lead")
            if stage not in ready_fix.STAGES or isinstance(stage, bool) or not isinstance(body, str):
                out["outcome"] = "skipped"
                return out
            if not any(r in FIXABLE for r in job.get("reasons", [])):
                out["notes"].append("only repairable reasons go to the fixer")
                return out
            body = norm(body)
            sha = body_sha(body)
            ok, _n, _codes = ready.ready_lint(body)
            stamp = (t.get("lint") or {}).get("stamp")
            if ok and stamp != "current" and not ad.wrote(ticket, sha):
                out["notes"].append("lint clean, stamp %s, and no fixer record for this body sha: not restamped, the job goes to the lead" % stamp)
                return out
            if ok and stamp == "current":
                out["notes"].append("lint clean and stamp current: nothing for the fixer")
                return out
            if callable(self.notify):
                esc = lambda tk, reasons, tries, s: ad.escalate_note(tk, reasons, s, self.notify, body)
            elif "BOARD_LINT" in job.get("reasons", []):
                esc = lambda tk, reasons, tries, s: True      # the driver keeps and sends the lead job, which names BOARD_LINT: no second one here
            else:
                esc = lambda tk, reasons, tries, s: ad.escalate(tk, lead, reasons, send, "ready fix failed after %d tries, body sha %s" % (tries, s[:8]))
            st0 = dict(self.state.get(ticket) or {})
            res = ready_fix.fix_ticket(ticket, body, fixer=ready_fixer.deterministic_fixer, lint=ready.ready_lint,
                                       write_body=ad.write_body, keep=ad.keep, restamp=ad.restamp,
                                       escalate=esc,
                                       stage=stage, stamp_state=stamp, state=st0, now=ad._at(), guard=ready_fix.invented)
            self.state[ticket] = res["store"]
            out.update(state=res["state"], tries=res["tries"], notes=res["notes"])
            if res["state"] in ("fixed", "restamped"):
                out["outcome"] = res["state"]
            elif res["state"] == "escalated":
                out["outcome"] = "escalated" if res["escalated"] else "held"
            if res["state"] in ("refused", "not_checked") and ad.write_reason:
                out["notes"].append("write: %s (%s)" % (ad.write_reason, ad.write_note))
                if ad.write_reason == "not_checked":
                    out["state"] = "not_checked"      # a refusal that is not a stale sha (e.g. no allow rule) is NOT CHECKED, never "the body changed"
        except Exception as e:
            out["notes"].append("the fixer layer failed: %s: %s" % (type(e).__name__, str(e)[:100]))
        return out
