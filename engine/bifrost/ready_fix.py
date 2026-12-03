"""Row 1884, piece a: the Ready fix loop. A ticket body that fails the Ready lint is rewritten by an INJECTED fixer, linted again, written by compare-and-set, restamped, and after the first try plus 2 retries it is escalated.
Pure: no file, no network, no store, no clock (now is handed in and only echoed). Every effect is a callable the caller passes in; nothing here is wired to a live caller.
The fixer is never trusted: its claim of success is not read. Only `lint` (run here on the new body) decides, and a body that drops a numbered point, an AP line, a DoD line or a test statement of the old body is invalid.
A fact that is wrong or missing (a type, a lint that raises, a keep that raises) is NOT CHECKED: the result says so, nothing is fixed, nothing raises.

fix_ticket(ticket, body, *, fixer, lint, write_body, keep, restamp, escalate, stage=None, stamp_state=None, state=None, now=None, max_retries=2, guard=None)
  stage        0 or 1 (a whole number, not a bool): the fixer works at stage 0-1 only; any other value is NOT CHECKED, nothing is called
  ticket       str (not empty) or int
  body         str, the body as read; its sha256 is the compare-and-set token
  fixer(ticket, body, reasons) -> new body (str); anything else, or a raise, is a failed try
  lint(body) -> (ok, ..., codes): the first item is the verdict, the last the failing codes (ready.ready_lint fits, so does a 2-tuple)
  write_body(ticket, new_body, expected_sha=sha_of_old) -> True when written; False or StaleBody = REFUSED (nothing written, no retry, the ticket is read again next sweep)
  guard(old_body, new_body) -> list of problems, [] = ok; None = no check. Any problem (or a raise) is a failed try. ready_fix.invented is the guard Live.fix passes (Q5: not on by default)
  keep(ticket, old_body, old_sha, new_sha=None, try_no=None): history in the KV; called with the OLD sha before the fixer (the original, no new_sha, no try_no) and again, per write, just before write_body with the new body's sha and the try number (1 = first try, 2 and 3 = the retries), so the stored row is (ticket, old sha, old body, new sha, try number, time)
  restamp(ticket, five_items_hash): called once, only on a lint-clean body
  escalate(ticket, reasons, tries, last_body_sha): called once per body sha
  stamp_state  "current" | "stale" | "none" | None (None = not given: only the lint decides, nothing is restamped for a clean body)
  state        what the caller stored from the last run: {"escalated_sha": sha|None}; None = {}
-> {ticket, state: untouched|fixed|restamped|escalated|not_checked|refused, tries, reasons, wrote, restamped, escalated, notes, store, at}
  store is the new state dict for the caller to keep (escalated_sha is set once escalate returned)."""
import hashlib
import re

from . import ready, ready_fixer
from .linear_re import Numbered, TestTail

STATES = ("untouched", "fixed", "restamped", "escalated", "not_checked", "refused")
STAGES = (0, 1)
STAMPS = ("current", "stale", "none")
PROTECTED = re.compile(r"^(?:\|\s*)?(?:AP\d+|DoD-?\d+)\b")
NUMBERED = Numbered(r"^\d+[.)]\s+(.*\S)\s*$", False, True)
TEST_TAIL = TestTail(r"\s*\|\s*test\s*:.*$", re.I)


class StaleBody(RuntimeError):
    """write_body raises this (or returns False) when the stored body no longer has the expected sha."""


def sha_of(body):
    return hashlib.sha256(body.encode()).hexdigest()


def _norm(body):
    return [" ".join(ln.split()) for ln in body.replace("\r\n", "\n").split("\n") if ln.strip()]


def dropped(old, new):
    """The points the new body lost: every AP/DoD line of the old body must be a line of the new one, and the statement of every numbered line must still be in the new body (its `| test:` tail and its number may change)."""
    nl = _norm(new)
    have, flat = set(nl), "\n".join(nl)
    out = []
    for ln in _norm(old):
        m = NUMBERED.match(ln)
        if PROTECTED.match(ln):
            if ln not in have:
                out.append(ln)
        elif m:
            stmt = TEST_TAIL.sub("", m.group(1)).strip()
            if stmt and stmt not in flat:
                out.append(ln)
    return out


_TEST_NAME = re.compile(r"\|\s*test\s*:\s*([\w./:#\[\]-]+)", re.I)


def _field_values(lines, key):
    out = set()
    for ln in lines:
        m = None if ready_fixer.NUMBERED.match(ln) else ready_fixer.FIELD_LOOSE.raw.match(" ".join(ln.split()))
        if m and m.group(1).lower() == key:
            out.add(m.group(3).strip(" *_`").rstrip(".,;").strip().casefold())
    return out


def invented(old, new):
    """The guard Live.fix passes as `guard`: -> the problems of a new body, [] when it only repairs format. Only the lines of the Five items section (from its heading, past a cut-short Test cases heading) may change, plus one blank line before the heading; a Size or Risk value and a test name of the new section must stand in the old section (letter case aside), so nothing a fixer made up is written."""
    doc = ready_fixer._Doc(old)
    h = ready_fixer._find_heading(doc)
    if h is None:
        return ["no Five items heading to repair"]
    end = ready_fixer._section_end(doc, h)
    if end < len(doc.lines) and ready_fixer.TEST_HEAD_LOOSE.match(doc.sq(end)) and ready.HEAD.match(doc.raw(end)):
        end = ready_fixer._section_end(doc, end)
    o, n = [x.rstrip("\r") for x in doc.lines], [x.rstrip("\r") for x in new.split("\n")]
    pre, post = o[:h], o[end:]
    if n[:h + 1] == pre + [""] and pre and pre[-1].strip():
        mid = n[h + 1:len(n) - len(post)]
    elif n[:h] == pre:
        mid = n[h:len(n) - len(post)]
    else:
        return ["a line before the section changed"]
    if len(n) < len(pre) + len(post) or (post and n[len(n) - len(post):] != post):
        return ["a line after the section changed"]
    bad = []
    for key in ("size", "risk"):
        new_v, old_v = _field_values(mid, key), _field_values(o[h:end], key)
        bad += ["%s %r is not in the old body" % (key, v) for v in sorted(new_v - old_v)]
    bad += ["test name %s is not in the old body" % t for t in _TEST_NAME.findall("\n".join(mid)) if t not in old]
    return bad


def _ticket_ok(t):
    return (isinstance(t, str) and bool(t.strip())) or (isinstance(t, int) and not isinstance(t, bool))


def _verdict(lint, body):
    """-> (ok, codes) or raises ValueError when the lint answer is malformed."""
    r = lint(body)
    if not isinstance(r, (tuple, list)) or len(r) < 2 or not isinstance(r[0], bool) or not isinstance(r[-1], (list, tuple)):
        raise ValueError("the lint answer is not (ok, ..., codes)")
    return r[0], [str(c) for c in r[-1]]


def _hash(body):
    return ready.five_items_hash(body) or sha_of(body)


def fix_ticket(ticket, body, *, fixer, lint, write_body, keep, restamp, escalate, stage=None, stamp_state=None, state=None, now=None, max_retries=2, guard=None):
    res = {"ticket": ticket, "state": "not_checked", "tries": 0, "reasons": [], "wrote": False, "restamped": False, "escalated": False, "notes": [], "store": {}, "at": now}

    def end(st, note=None):
        res["state"] = st
        if note:
            res["notes"].append(note)
        return res

    if not (isinstance(stage, int) and not isinstance(stage, bool) and stage in STAGES):
        return end("not_checked", "the fixer works at stage 0-1 only")
    if not _ticket_ok(ticket):
        return end("not_checked", "ticket is not a text or a whole number")
    if not isinstance(body, str):
        return end("not_checked", "no body text given, nothing was checked")
    if not all(callable(f) for f in (fixer, lint, write_body, keep, restamp, escalate)):
        return end("not_checked", "an adapter is not callable")
    if stamp_state is not None and stamp_state not in STAMPS:
        return end("not_checked", "stamp_state is not current, stale, none or None")
    if state is not None and not isinstance(state, dict):
        return end("not_checked", "state is not a dict")
    if not isinstance(max_retries, int) or isinstance(max_retries, bool) or max_retries < 0:
        return end("not_checked", "max_retries is not a whole number from 0")
    store = dict(state or {})
    res["store"] = store
    sha = sha_of(body)
    try:
        ok, codes = _verdict(lint, body)
    except Exception as e:
        return end("not_checked", "the lint did not run: %s: %s" % (type(e).__name__, e))
    if ok:
        if stamp_state in (None, "current"):
            return end("untouched", None if stamp_state else "stamp state not given, only the lint was checked")
        res["reasons"] = ["STAMP_" + stamp_state.upper()]
        try:                                    # a rewritten, lint-clean body whose stamp did not land: the stamp only
            r = restamp(ticket, _hash(body))
        except Exception as e:
            return end("not_checked", "the restamp failed: %s: %s" % (type(e).__name__, e))
        if r is False:
            return end("not_checked", "the restamp was refused")
        res["restamped"] = True
        return end("restamped", "lint clean, stamp %s: restamped only, no rewrite" % stamp_state)
    res["reasons"] = codes
    if store.get("escalated_sha") == sha:
        return end("escalated", "already escalated for this body: the fixer is not called again until the body changes")
    try:
        kept = keep(ticket, body, sha)          # the original is saved before any write
    except Exception as e:
        return end("not_checked", "the original was not kept, so nothing was written: %s: %s" % (type(e).__name__, e))
    if kept is False:
        return end("not_checked", "the original was not kept (keep returned False), so nothing was written")
    for n in range(1 + max_retries):
        res["tries"] = n + 1
        try:
            new = fixer(ticket, body, list(codes))
        except Exception as e:
            res["notes"].append("try %d: the fixer raised %s: %s" % (n + 1, type(e).__name__, e))
            continue
        if not isinstance(new, str):
            res["notes"].append("try %d: the fixer did not return text" % (n + 1))
            continue
        if new == body:
            res["notes"].append("try %d: the fixer returned the same body" % (n + 1))
            continue
        lost = dropped(body, new)
        if lost:
            res["notes"].append("try %d: the fixer dropped %d point(s): %s" % (n + 1, len(lost), lost[0][:60]))
            continue
        if guard is not None:                   # an optional check that the new body only repairs format (invented)
            try:
                why = guard(body, new)
            except Exception as e:
                why = ["the guard did not run: %s" % type(e).__name__]
            if why:
                res["notes"].append("try %d: the new body is not a format repair: %s" % (n + 1, why[0][:80]))
                continue
        try:
            nok, ncodes = _verdict(lint, new)   # the lint decides, never the fixer
        except Exception as e:
            res["notes"].append("try %d: the lint did not run on the new body: %s" % (n + 1, type(e).__name__))
            continue
        if not nok:
            res["notes"].append("try %d: the new body still fails: %s" % (n + 1, ",".join(ncodes)))
            continue
        try:
            kept = keep(ticket, body, sha, sha_of(new), n + 1)      # the row of this write, with its try number, before the write
        except Exception as e:
            return end("not_checked", "the history row of the write was not kept, so nothing was written: %s: %s" % (type(e).__name__, e))
        if kept is False:
            return end("not_checked", "the history row of the write was not kept (keep returned False), so nothing was written")
        try:
            wrote = write_body(ticket, new, expected_sha=sha)
        except StaleBody:
            wrote = False
        except Exception as e:
            return end("not_checked", "the write failed, the stored body is unknown: %s: %s" % (type(e).__name__, e))
        if wrote is not True:
            return end("refused", "the stored body changed (sha mismatch): nothing was written, nothing was stamped, read it again next sweep")
        res["wrote"] = True
        try:
            r = restamp(ticket, _hash(new))
        except Exception as e:
            return end("not_checked", "the body was rewritten but the restamp failed (the next sweep restamps only): %s: %s" % (type(e).__name__, e))
        if r is False:
            return end("not_checked", "the body was rewritten but the restamp was refused (the next sweep restamps only)")
        res["restamped"] = True
        return end("fixed", "try %d fixed it" % (n + 1))
    try:
        r = escalate(ticket, list(codes), res["tries"], sha)
    except Exception as e:
        return end("not_checked", "the escalation was not sent, it is tried again next sweep: %s: %s" % (type(e).__name__, e))
    if r is False:
        return end("not_checked", "the escalation was not sent, it is tried again next sweep")
    store["escalated_sha"] = sha
    res["escalated"] = True
    return end("escalated", "%d tries failed" % res["tries"])
