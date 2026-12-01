"""Row 1884, piece c: the live wiring of the ready fixer. It builds the REAL adapters for ready_fix.fix_ticket around an injected Dum-E client and injected KV handles, and gives ready_driver.drive one entry point (Live.fix).
LIVE, NO SHADOW (by order): the fix writes. Safety = the lint decides, the compare-and-set, 2 retries then a job to the lead, stage 0-1 only, and a kill switch read at every sweep.
KILL SWITCH: env BIFROST_READY_FIX_LIVE = 0 / off / false / no / stop turns the fix off (then drive sends the one job to the lead, as before); a config dict {"ready_fix_live": false} does the same. Default ON.

NOTE FOR READERS OF ready_fix.fix_ticket: piece a treats ONLY a literal False or a raise as a failed keep / restamp / escalate, and ONLY a literal True as a written body. A keep that returns 0 or None counts as KEPT there.
So every adapter here returns a strict bool (True or False) and never raises, never 0 / None / a revision number.

Injected handles (nothing here opens a store, a socket or a file):
  dume    send(op, repo, target, payload, requester, key, reason="", wait=90) -> dict with "status" done|noop on success (same shape as tower dume_client.send); never raises
  hist    a KVLedger-like handle on the ISSUEBODY bucket: get(key) -> (dict, rev)|None (raises on a failed read), .guard, .b, .by, .log_path, ._run (see kv_ledger.KVLedger)
  items   the same kind of handle on the ITEMS bucket (the ticket rows)
Every KV write goes through hist.guard.write / items.guard.write (the guarded path), mode create (history) or update with last=rev (the row): never sqlite, never a second ledger.

Keys in the ISSUEBODY bucket:
  history.<ticket>.<old_sha>   {ticket, old_sha, body, at, by, reason}: the full old body, created BEFORE the edit is sent (a repeat of the same body is a no-op)
  wrote.<ticket>.<new_sha>     {ticket, new_sha, old_sha, at, by}: created BEFORE the edit is sent; it is the proof that the fixer wrote that exact body.
The resume guard: a lint-clean body with a stale or missing stamp is restamped ONLY when wrote.<ticket>.<sha of the body now> exists. Any other body (a human edit after the fix) is NOT restamped: the one job to the lead goes out.
sha = sha256 of the FULL body with CRLF turned into LF (the compare-and-set token Dum-E compares with the live GitHub body).

ASSUMED, NOT CHECKED against the real Dum-E: op "issue.edit_body" (repo "plan", target = the ticket number as text) with payload {number, expected_body_sha, new_body, reason, by}; success = status done or noop and no ok:false / refused in the reply;
a refusal carries refused "STALE" (stale sha) or any other code (e.g. the allow rule is missing: Dum-E refuses the op); the reply may carry new_body_sha, which must equal the sha of the body sent. Dum-E's allow rule for the op is added outside this repo: a refusal is NOT CHECKED, nothing is stamped, one job goes to the lead.
The restamp writes the KV row field ready_hash (guarded, compare-and-set on the row revision); no other stamp writer exists in this repo. NOT CHECKED: that this is the REVIEW stamp the board lint reads (open question 5 of the row).
Who calls it: nothing in this repo runs ready_driver.drive (the sweep runner only reports rungs; the writer of the job lives on the tower). Documented call: ready_driver.drive(tickets, now, live=True, send=send, move=move, open_jobs=open_jobs, fix=Live(...).fix)."""
import hashlib
import os

from . import kv_ledger, poller, ready, ready_fix, ready_fixer, ready_driver

ENV = "BIFROST_READY_FIX_LIVE"
OFF = ("0", "off", "false", "no", "stop")
OP = "issue.edit_body"
FIXABLE = ("READY_LINT", "STAMP_STALE", "STAMP_NONE", "HASH_DIFFERS")
DUME_OK = ("done", "noop")


def live_enabled(env=None, config=None):
    """Read at every sweep. False when the env value or the config key says off; True otherwise (default ON)."""
    env = os.environ if env is None else env
    if str(env.get(ENV, "")).strip().lower() in OFF:
        return False
    if isinstance(config, dict) and config.get("ready_fix_live") is False:
        return False
    return True


def norm(body):
    return body.replace("\r\n", "\n")


def body_sha(body):
    return hashlib.sha256(norm(body).encode()).hexdigest()


class Adapters:
    def __init__(self, dume, hist, items, by, now, requester=None, wait=90):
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
            return r is not None and r is not False
        except Exception:
            return False

    def keep(self, ticket, old_body, old_sha):
        if not isinstance(old_body, str) or old_sha != body_sha(old_body):
            return False
        rec = {"ticket": str(ticket), "old_sha": old_sha, "body": norm(old_body), "at": self._at(), "by": self.by, "reason": "ready fix: original body kept before the edit"}
        return self._create("history.%s.%s" % (ticket, old_sha), rec, lambda d: isinstance(d, dict) and d.get("body") == norm(old_body), "ready_fix.keep", rec["reason"]) is True

    def _stage_ok(self, ticket):
        got = self.items.get(ticket)
        if got is None:
            return False, None
        st = kv_ledger.row_engine_stage(got[0], ticket)[0]
        return st in ready_fix.STAGES, got

    def write_body(self, ticket, new_body, expected_sha=None):
        """True only when Dum-E says the body is written. False otherwise; self.write_reason says stale or not_checked."""
        self.write_reason, self.write_note = "not_checked", ""
        try:
            if not isinstance(new_body, str) or not isinstance(expected_sha, str) or not expected_sha:
                self.write_note = "no new body or no expected sha"
                return False
            ok, _row = self._stage_ok(ticket)
            if not ok:
                self.write_note = "the ticket row is not at stage 0-1 (or not read): no edit sent"
                return False
            nsha = body_sha(new_body)
            rec = {"ticket": str(ticket), "new_sha": nsha, "old_sha": expected_sha, "at": self._at(), "by": self.by}
            if not self._create("wrote.%s.%s" % (ticket, nsha), rec, lambda d: isinstance(d, dict) and d.get("new_sha") == nsha, "ready_fix.wrote", "ready fix: the fixer is about to write this body"):
                self.write_note = "the wrote record was not saved: no edit sent"
                return False
            tnum = int(ticket) if str(ticket).isdigit() else str(ticket)
            payload = {"number": tnum, "expected_body_sha": expected_sha, "new_body": norm(new_body), "reason": "ready fix: template repair", "by": self.by}
            key = poller.dume_key("ready-fix", ticket, expected_sha, nsha)
            self.edits_sent += 1
            res = self.dume(OP, "plan", str(ticket), payload, self.requester, key, "ready fix: template repair", wait=self.wait)
        except Exception as e:
            self.write_note = "%s: %s" % (type(e).__name__, str(e)[:100])
            return False
        return self._reply(res, nsha)

    def _reply(self, res, nsha):
        if not isinstance(res, dict):
            self.write_note = "Dum-E gave no reply"
            return False
        inner = res.get("result") if isinstance(res.get("result"), dict) else (res.get("detail") if isinstance(res.get("detail"), dict) else {})
        refused = inner.get("refused") or res.get("refused")
        if refused:
            self.write_reason = "stale" if str(refused).upper() == "STALE" else "not_checked"
            self.write_note = "Dum-E refused: %s" % str(refused)[:60]
            return False
        if res.get("status") not in DUME_OK or inner.get("ok") is False or res.get("ok") is False:
            self.write_note = "Dum-E did not write it: status %s %s" % (res.get("status"), str(inner.get("error") or "")[:80])
            return False
        got = inner.get("new_body_sha")
        if got is not None and got != nsha:
            self.write_note = "Dum-E reports another body sha than the one sent"
            return False
        self.write_reason = None
        return True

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
            return r is not None and r is not False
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

    def wrote(self, ticket, sha):
        try:
            got = self.hist.get("wrote.%s.%s" % (ticket, sha))
            return got is not None and isinstance(got[0], dict) and got[0].get("new_sha") == sha
        except Exception:
            return False


class Live:
    """live = Live(dume, hist, items, by, now); drive(..., fix=live.fix). live.state = {ticket: store} is the caller's to keep between sweeps (escalated_sha); live.ad has the adapters."""

    def __init__(self, dume, hist, items, by, now, state=None, requester=None, wait=90):
        self.ad = Adapters(dume, hist, items, by, now, requester, wait)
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
            st0 = dict(self.state.get(ticket) or {})
            res = ready_fix.fix_ticket(ticket, body, fixer=ready_fixer.deterministic_fixer, lint=ready.ready_lint,
                                       write_body=ad.write_body, keep=ad.keep, restamp=ad.restamp,
                                       escalate=lambda tk, reasons, tries, s: ad.escalate(tk, lead, reasons, send, "ready fix failed after %d tries, body sha %s" % (tries, s[:8])),
                                       stage=stage, stamp_state=stamp, state=st0, now=ad._at())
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
