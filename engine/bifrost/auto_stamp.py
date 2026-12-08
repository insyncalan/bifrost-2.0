"""Row 1914 (G11 C17): automatic stamping. Pure, no I/O, no clock, no model. SHADOW first: nothing is written unless live is exactly True.

stamp_decision(body, hash, lint_results, expected_codes, ticket, lead) -> {"stamps": [...], "jobs": [...]}
  lint_results = [{code, ok}] as the CALLER ran them: every ticket_lint rule plus one entry coded READY (ready.ready_lint). expected_codes = every code the caller ran.
  AP1 pass (every code but L8 ok, READY ok) -> one stamp {ticket, hash, actor: "engine"}, no job.
  AP2 fail -> no stamp, one job {ticket, lead, job: "make it compliant", codes: failing codes (L8 never listed)}.
  AP3 stamp_valid(stamp, current_hash): a stamp holds only for the exact five_items_hash it was written on.
  AP4 refuses with ValueError "not checked" when an expected code other than L8 is missing, or has ok that is not True/False, or is marked skipped; when READY is missing; when expected_codes is empty; when hash is not the five_items_hash of the body; when a fail has no lead. L8 alone failing is a pass.
drive(tickets, live=False, write=None, send=None, done=(), owners=None) -> {"shadow", "items", "written", "skipped", "done", "not_checked"} (+ "lead_mismatch" when owners is given)
  Row 2214: owners = {ticket: KV row} (None or a missing key = no KV row) turns the KV owner into the lead of a failing ticket: owner_lead(row) is the one rule (a single printable token, no space or control character); no readable owner = not checked with the reason, no job. A facts lead that differs from the KV owner is listed in rep["lead_mismatch"] and the KV owner is used. owners=None: the facts lead, as before. Pure: the caller reads the KV (read only).
  tickets = {ticket: {body, lint, expected, lead}}. One write (and one job) per (ticket, hash): the key goes to "done" after the call returned, the caller hands "done" back next sweep. A failing writer or sender is listed in not_checked, never hidden, its key not marked. Live needs both write(stamp) and send(job): DriverError otherwise.
  Row 2214 (R4 10:09): a write/send call counts as done ONLY on a clean return that is not None, not False and not a dict/object carrying an error; None, False, {"error": ..} or a raised exception = failed (key not marked or un-marked, retried next sweep, one not_checked line). Without owners the facts lead goes through safe_code ONLY (no roster check, so a facts lead like "lead-a" stays valid); the KV owner is the roster-checked one. LEAD_ROSTER mirrors ledger_cmds LEADS; the real file is outside this repo, so it is a named constant here, not an import.
LIMIT (row 2214): a crash between the write-ahead persist and the send loses that job once (named limit, no change).
LIMIT: not built here: the tower caller that runs ticket_lint and ready_lint and builds lint_results, the install (cron), the board stamp line (the write function). The tower ticket_lint is not importable here; the same code as the stage 0 gate is the caller's duty. NOT CHECKED: any live write."""
from bifrost import ready

ACTOR = "engine"
JOB = "make it compliant"
READY = "READY"
SKIP = "L8"
NC = "not checked"
MAX_LINT = 1000       # lint entries or expected codes per ticket: more is not a lint list of this tool
OWNER_MAX = 64
CODE_MAX = 32         # characters of one lint code in a job or a message
JOB_CODES_MAX = 50    # codes listed in one job
# Row 2214: the fixed lead roster, ASCII, lower case, exact match. Source: tower-patch/test_hawkeye_known_lead.py (TEAM without "tower", plus "hawkeye" as the patch adds it to ledger_verify.LEADS).
LEAD_ROSTER = ("cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "hawkeye")
_CODE_OK = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")


def safe_code(c):
    """Row 2214: any text -> one short plain token for a job, a job line or a message: only ASCII letters, digits . _ - are kept (no @, backtick, $, newline, control or other metachar), at most CODE_MAX characters, never empty."""
    t = "".join(ch for ch in str(c) if ch in _CODE_OK)[:CODE_MAX]
    return t or "invalid"


class DriverError(RuntimeError):
    pass


def _nc(why):
    return ValueError("%s: %s" % (NC, why))


def _hash_ok(h):
    return isinstance(h, str) and len(h) == 64 and all(c in "0123456789abcdef" for c in h)


def _checked(body, h, lint_results, expected_codes):
    """-> {code: ok} or ValueError 'not checked'."""
    if not isinstance(body, str) or not _hash_ok(h) or ready.five_items_hash(body) != h:
        raise _nc("the hash is not the five_items_hash of the body")
    if not ready.section_lines(body):
        raise _nc("the Five items section is missing or empty")      # row 2178: an empty section hashes to e3b0c442 and must not stamp
    if not isinstance(lint_results, list) or not all(isinstance(r, dict) for r in lint_results):
        raise _nc("lint results must be a list of {code, ok}")
    if not isinstance(expected_codes, (list, tuple)) or not all(isinstance(c, str) for c in expected_codes):
        raise _nc("expected lint codes must be a list of strings")
    if len(lint_results) > MAX_LINT or len(expected_codes) > MAX_LINT:
        raise _nc("more than %d lint results or expected codes" % MAX_LINT)
    if not [c for c in expected_codes if c not in (SKIP, READY)]:
        raise _nc("no expected lint codes")      # row 2178: READY alone is not a lint run
    if not all(isinstance(r.get("code"), str) for r in lint_results):
        raise _nc("every lint result needs a string code")
    got = {}
    for r in lint_results:
        if r.get("skipped") or not isinstance(r.get("ok"), bool):
            if r.get("code") != SKIP:
                raise _nc("lint code %s was skipped or has no verdict" % safe_code(r.get("code")))
            continue
        if r["code"] in got and got[r["code"]] != r["ok"]:
            raise _nc("lint code %s has conflicting results" % safe_code(r["code"]))
        got[r["code"]] = r["ok"]
    for c in list(expected_codes) + [READY]:
        if c != SKIP and c not in got:
            raise _nc("lint code %s has no result" % safe_code(c))
    return got


def call_error(r):
    """Row 2214: a write/send call's return value -> why text when it is a failure (None, False, a dict or object with a truthy error), else None. The text never echoes a raw value."""
    if r is None or r is False:
        return "returned %s" % r
    e = r.get("error") if isinstance(r, dict) else getattr(r, "error", None)
    if e:
        return "returned an error (%s)" % safe_code(e)
    return None


def owner_lead(row):
    """Row 2214. A KV row -> (lead, None) or (None, why). The lead is the row's `owner` only when it is exactly one name of LEAD_ROSTER (ASCII, lower case, exact match); anything else is (None, why), never a guess. The why never echoes the value."""
    if row is None:
        return None, "no KV row for the ticket, the job has nobody to go to"
    if not isinstance(row, dict):
        return None, "the KV row is not an object, the job has nobody to go to"
    o = row.get("owner")
    if o is None:
        return None, "the KV row has no owner, the job has nobody to go to"
    if not isinstance(o, str):
        return None, "the KV owner is not a string, the job has nobody to go to"
    if not o:
        return None, "the KV owner is empty, the job has nobody to go to"
    if len(o) > OWNER_MAX or not o.isascii() or any(c.isspace() or not c.isprintable() for c in o):
        return None, "the KV owner is not a single name (a space, a control character, not ASCII or too long), the job has nobody to go to"
    if o not in LEAD_ROSTER:
        return None, "the KV owner is not a name of the lead roster, the job has nobody to go to"
    return o, None


def stamp_decision(body, hash, lint_results, expected_codes, ticket="", lead=None, lead_why=None):
    got = _checked(body, hash, lint_results, expected_codes)
    failing = sorted(c for c, ok in got.items() if not ok and c != SKIP)
    if not failing:
        return {"stamps": [{"ticket": ticket, "hash": hash, "actor": ACTOR}], "jobs": []}
    if not isinstance(lead, str) or not lead:
        raise _nc(lead_why or "a failing ticket has no lead to send the job to")
    return {"stamps": [], "jobs": [{"ticket": ticket, "lead": lead, "job": JOB, "codes": sorted({safe_code(c) for c in failing})[:JOB_CODES_MAX]}]}


def stamp_valid(stamp, current_hash):
    """True only when the stamp was written by the engine on exactly current_hash (any body change gives another hash)."""
    return (isinstance(stamp, dict) and stamp.get("actor") == ACTOR and _hash_ok(current_hash)
            and stamp.get("hash") == current_hash)


def ticket_ok(t):
    """row 2178: a ticket key is an int above 0 (not a bool) or a string of ASCII digits without a leading zero, nothing else"""
    if type(t) is int:
        return t > 0
    return isinstance(t, str) and t.isascii() and t.isdigit() and not t.startswith("0")


def drive(tickets, live=False, write=None, send=None, done=(), owners=None, persist=None):
    if not isinstance(tickets, dict):
        raise _nc("tickets must be a mapping of ticket to object")
    if owners is not None and not isinstance(owners, dict):
        raise _nc("owners must be a mapping of ticket to KV row")
    if not (isinstance(done, (list, tuple, set, frozenset)) and all(isinstance(k, str) for k in done)):
        raise _nc("done must be a list of keys")
    live = live is True
    if live and not (callable(write) and callable(send)):
        raise DriverError("live needs write(stamp) and send(job)")
    seen = set(done)
    rep = {"shadow": not live, "items": [], "written": [], "skipped": [], "done": list(done), "not_checked": []}
    if owners is not None:
        rep["lead_mismatch"] = []
    for t, f in tickets.items():
        try:
            if not ticket_ok(t):
                raise _nc("the ticket key is not ASCII digits without a leading zero")
            f = f if isinstance(f, dict) else {}
            body = f.get("body")
            lead, why = f.get("lead"), None
            if owners is not None:
                lead, why = owner_lead(owners.get(t))
            elif isinstance(lead, str) and lead:
                lead = safe_code(lead)               # no KV: the facts lead is made one plain token, nothing else
            d = stamp_decision(body, ready.five_items_hash(body) if isinstance(body, str) else None, f.get("lint"), f.get("expected"), ticket=str(t), lead=lead, lead_why=why)
        except Exception as e:
            rep["not_checked"].append({"ticket": t, "why": str(e)[:120]})
            continue
        fl = f.get("lead")
        if owners is not None and d["jobs"] and isinstance(fl, str) and fl and fl != lead:
            rep["lead_mismatch"].append({"ticket": t, "facts_lead": safe_code(fl), "kv_owner": lead})
        rep["items"].append({"ticket": t, **d})
        if not live:
            continue
        for kind, call, xs in (("stamp", write, d["stamps"]), ("job", send, d["jobs"])):
            for x in xs:
                k = "%s|%s|%s" % (kind, t, x.get("hash") or ready.five_items_hash(body))
                if k in seen:
                    rep["skipped"].append(t)
                    continue
                if persist is not None:
                    # write-ahead, fail closed: the key is saved BEFORE the call; a save that fails means no call (never a second send later)
                    rep["done"].append(k)
                    try:
                        persist(list(rep["done"]))
                    except Exception:
                        rep["done"].remove(k)           # nothing was sent: the key must not reach a later save (else the job is lost)
                        rep["not_checked"].append({"ticket": t, "why": "%s not sent: the state could not be saved first" % kind})
                        continue
                try:
                    err = call_error(call(x))
                except Exception as e:
                    err = str(e)[:80]
                if err is not None:
                    rep["not_checked"].append({"ticket": t, "why": "%s write failed: %s" % (kind, err)})
                    if persist is not None:
                        rep["done"].remove(k)
                        try:
                            persist(list(rep["done"]))
                        except Exception:
                            rep["done"].append(k)       # could not un-mark: the key stays (fail closed)
                    continue
                seen.add(k)
                if persist is None:
                    rep["done"].append(k)
                if kind == "stamp":
                    rep["written"].append(t)
    return rep
