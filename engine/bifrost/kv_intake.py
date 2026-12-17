"""kv_intake (row 1918): the KV row of a NEW plan-repo ticket, from the Collector's TICKET_CREATED event (GitHub evidence), stage 0 Backlog, created ONLY by the Dum-E op ledger.create (row 2261: no in-process guard.write create here; the guard write is the Dum-E consumer's).
Pure plan + one guarded create; the readers (events.list, issue.get) and the bucket are injected. No sqlite, no second store, no GitHub write.
The row: {row, stage: 0, stage_numbering: 2, title, release '', owner '', pr None, hold '', src, by, ts (int), entered (int, the same value as ts: the stage 0 clock start the sweep reads; whole seconds, not ISO text, because sweep_tick and sweep_runner read only int seconds)} (clark-plan #2115) (row 1878 step 6b: the new row is written with the NEW numbering, the old numbers are refused). Set empty by this tool, never to a value: owner (NOT CHECKED, the lead sets it), release, pr, hold. Never set: ready_hash.
The key is the plan issue number as text. A key that is already there (any stage, any value) is never written: it is counted as exists. A read or a write that fails is NOT CHECKED for that ticket, never a traceback, never 'nothing new'.
NOT CHECKED here: the real issue.get reply (the title is read from _data[N].title or rows[].title, the shapes the other issue.get readers use), the live bucket, the real events.list reply."""
import re
from datetime import datetime, timezone

BY = "feed-intake"
CMD = "feed-intake"
PLAN_REPO = "insyncalan/clark-plan"
READ_OPS = ("events.list", "issue.get", "pr.get")      # the only Dum-E ops this run may send (GET-only)
OK = ("done", "noop")
MAX_TICKET_DIGITS = 9
MAX_TITLE = 1000      # the longest issue.get title that is read at all (longer = no title, NOT CHECKED)
STORED_TITLE = 256      # the longest title that is stored (a longer one is cut, with a note)
DEFAULT_MAX_CREATES = 20
_BAD_CHARS = re.compile("[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]+")
ROW_KEYS = ("row", "stage", "stage_numbering", "title", "release", "owner", "pr", "hold", "src", "by", "ts", "entered")      # what new_row sets
FIRST_N = 10      # how many ticket numbers the shadow line names

def ticket_of(ev):
    """PURE. The plan issue number text of an event, or None: only a text of ASCII digits without a leading zero, up to 9 digits (int, bool, float, list, None, huge numbers are not tickets)."""
    t = ev.get("ticket") if isinstance(ev, dict) else None
    if isinstance(t, str) and t.isascii() and t.isdigit() and not t.startswith("0") and len(t) <= MAX_TICKET_DIGITS:
        return t
    return None

def check_event(ev, plan_repo=PLAN_REPO):
    """PURE. (ticket, None) for a usable TICKET_CREATED event, else (None, reason text). Reasons: no ticket / not text digits, a pull request or another repo in the evidence, no actor, no readable time."""
    if not isinstance(ev, dict):
        return None, "the event is not an object"
    t = ticket_of(ev)
    if t is None:
        return None, "the event has no ticket number as text digits (%s)" % type(ev.get("ticket")).__name__
    ev_url = ev.get("evidence")
    if ev_url is not None:
        if not isinstance(ev_url, str):
            return None, "the evidence is not text"
        if "/pull/" in ev_url:
            return None, "the evidence is a pull request, not a plan issue"
        m = re.match(r"^https://github\.com/([^/]+/[^/]+)/issues/([0-9]+)\Z", ev_url)
        if m is None or m.group(1) != plan_repo or m.group(2) != t:
            return None, "the evidence is not the plan issue %s of %s" % (t, plan_repo)
    if not isinstance(ev.get("actor"), str) or not ev["actor"].strip():
        return None, "the event has no actor"
    when = ev.get("time")
    if not isinstance(when, str) or not when.strip():
        return None, "the event has no time"
    why = time_problem(when)
    if why:
        return None, why
    return t, None

TIME_FORM = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})\Z")
TIME_MIN = datetime(2000, 1, 1, tzinfo=timezone.utc)
TIME_MAX = datetime(2100, 1, 1, tzinfo=timezone.utc)

def time_problem(when):
    """PURE. Row 2182: None when the time is a full ISO form with an explicit zone (Z or +hh:mm) between 2000-01-01 and 2100-01-01, else the reason text."""
    if not TIME_FORM.match(when):
        return "the event time is not a full ISO time with an explicit zone"
    try:
        d = datetime.fromisoformat(when)
    except ValueError:
        return "the event time is not readable"
    if not TIME_MIN <= d < TIME_MAX:
        return "the event time is outside 2000-01-01 to 2100-01-01"
    return None

def title_of(res, ticket):
    """PURE. The title text inside an issue.get reply (_data[N].title or rows[].title, at the top or under detail), or None. A document that names another issue number is not read."""
    if not isinstance(res, dict) or res.get("status") not in OK:
        return None
    for box in (res, res.get("detail") if isinstance(res.get("detail"), dict) else None):
        if not isinstance(box, dict):
            continue
        data = box.get("_data")
        d = data.get(str(ticket)) if isinstance(data, dict) else None
        if isinstance(d, dict) and _num_ok(d.get("number"), ticket) and _title_ok(d.get("title")):
            return d["title"].strip()
        rows = box.get("rows")
        for r in rows if isinstance(rows, list) else ():
            if isinstance(r, dict) and str(r.get("row")) == str(ticket) and _title_ok(r.get("title")):
                return r["title"].strip()
    return None

def _num_ok(n, ticket):
    return n is None or (type(n) is int and str(n) == str(ticket))

def _title_ok(t):
    return isinstance(t, str) and bool(t.strip()) and len(t) <= MAX_TITLE

def clean_title(text):
    """PURE. The stored title: every run of control characters (C0, DEL, C1, U+2028/2029, bidi marks and overrides, lone surrogates) becomes one space, runs of spaces are collapsed, the result is cut at STORED_TITLE characters and stripped. May be ''."""
    t = re.sub(" {2,}", " ", _BAD_CHARS.sub(" ", text)).strip()
    return t[:STORED_TITLE].strip()

def _ts_int(when):
    """PURE. The event time (ISO text, checked by check_event) as whole seconds since 1970; a time without a zone is read as UTC."""
    d = datetime.fromisoformat(when)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp())

def new_row(ev, title):
    """PURE. The stage 0 row of a new ticket (clark-plan #2115: ledger verify I1 needs row == key, I2 needs release, owner, pr, hold and an int ts): row (int), stage, stage_numbering 2, title, src (the evidence link, else the event id), by, ts (int seconds of the event time), entered (the same int as ts: the stage 0 clock start the sweep reads), and the empty release '', owner '', pr None, hold ''."""
    src = ev.get("evidence") if isinstance(ev.get("evidence"), str) else ev.get("event_id")
    ts = _ts_int(ev["time"])
    return {"row": int(ev["ticket"]), "stage": 0, "stage_numbering": 2, "title": title, "release": "", "owner": "", "pr": None, "hold": "",
            "src": src if isinstance(src, str) else "github:issue:%s:opened" % ev.get("ticket"), "by": BY, "ts": ts, "entered": ts}

def intake_event(work, unread, ev, out, plan_repo=PLAN_REPO):
    """PURE. One TICKET_CREATED event over `work` ({ticket: row}); updates out = {creates: [(ticket, ev)], exists: [ticket], not_checked: [text], seen_new: set}. Never raises."""
    t, why = check_event(ev, plan_repo)
    if t is None:
        tn = ev.get("ticket") if isinstance(ev, dict) else None
        out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (tn if isinstance(tn, (str, int)) and not isinstance(tn, bool) and len(str(tn)) < 40 else "?", why))
        return
    if t in unread:
        out["not_checked"].append("NOT CHECKED: ticket %s: its KV row could not be read, no create" % t)
        out["unread_hit"] = True
        return
    if t in work:
        if t not in out["exists"] and t not in out["seen_new"]:
            out["exists"].append(t)
        return
    work[t] = {"stage": 0, "stage_numbering": 2}      # a second event of the same ticket in this run is not created again
    out["seen_new"].add(t)
    out["creates"].append((t, ev))

def create_row(kvl, ticket, row, reason):
    """I/O. Row 2261 (AP2): the in-process guarded create is REFUSED. Intake creates a row only through create_via_dume (the Dum-E op ledger.create). -> ("not_checked", text). Never raises, never writes."""
    return "not_checked", "in-process create refused: intake creates only through Dum-E ledger.create"

def create_via_dume(send, ticket, row, requester, reason):
    """I/O (row 2261, AP1/AP2/AP6). Sends ONE Dum-E op ledger.create (repo plan, target ticket, payload title/src/by/ts (ts = int seconds of the event time, row 2261 R4), requester feed-intake, stable key ledger-create-<ticket>). Only done and noop are success (as dume_client says): done -> ("created", None), noop -> ("exists", None), anything else (queued, error, refused, a raise) -> ("not_checked", text). Never raises. The read-back of the new row (AP6) is the caller's: see read_back."""
    payload = {"title": row.get("title"), "src": row.get("src"), "by": row.get("by", BY)}
    if type(row.get("ts")) is int:
        payload["ts"] = row["ts"]
    if row.get("owner"):      # row 2371: the board Team of a Backlog card; the event path never sets one
        payload["owner"] = row["owner"]
    try:
        res = send(op="ledger.create", repo="plan", target=str(ticket), payload=payload, requester=requester, key="ledger-create-%s" % ticket, reason=reason)
    except Exception as e:      # noqa: BLE001
        return "not_checked", "ledger.create raised %s, nothing known" % type(e).__name__
    st = res.get("status") if isinstance(res, dict) else None
    if st == "done":
        return "created", None
    if st == "noop":
        return "exists", None
    return "not_checked", "ledger.create gave status %s, not a success" % (st if isinstance(st, str) and len(st) < 40 else "?")

def existing_info(kvl, ticket):
    """I/O (row 2182 kept under row 2261). The key is there (Dum-E said noop): -> ("exists", {"stage": the stored row's stage or None, "incomplete": bool}) (incomplete = the stored value is not a row with every key new_row sets) or ("not_checked", text) when the key cannot be read. Never raises, never writes."""
    try:
        got = kvl.get(ticket)
    except Exception:      # noqa: BLE001
        return "not_checked", "the stored row could not be read"
    if got is None:
        return "not_checked", "ledger.create said the row exists but the key reads empty"
    if isinstance(got, tuple) and len(got) == 2:      # the real KVLedger.get answers (row dict, revision)
        got = got[0]
    return "exists", {"stage": got.get("stage") if isinstance(got, dict) else None, "incomplete": not isinstance(got, dict) or any(k not in got for k in ROW_KEYS)}

def read_back(kvl, ticket, row):
    """I/O (AP6). -> (None, revision) when the stored row of ticket equals the planned `row` on the planned fields, else (text, None): a NOT CHECKED text (unreadable) or a differing-fields text. Never raises."""
    try:
        got = kvl.get(ticket)
    except Exception:      # noqa: BLE001
        return "the new row could not be read back", None
    rev = None
    if isinstance(got, tuple) and len(got) == 2:      # kv_ledger.get gives (row, revision)
        got, rev = got
    if not isinstance(got, dict):
        return "the new row could not be read back", None
    bad = [k for k in ("row", "stage", "stage_numbering", "title", "release", "owner", "pr", "hold", "src", "by") if got.get(k) != row.get(k)]
    return (("the new row read back differs in: %s" % ",".join(bad)), None) if bad else (None, rev)

def apply_creates(kvl, creates, get_title, plan_repo=PLAN_REPO, max_creates=DEFAULT_MAX_CREATES, stored_title=None, create=None):
    """I/O. For each planned (ticket, event): one issue.get for the title (get_title(ticket) -> reply, may raise), then the guarded create. One bad ticket is listed, the next is still done.
    create(ticket, row, reason) -> (state, info): the Dum-E create (row 2261); None = the refused in-process create_row, so nothing is written.
    At most max_creates rows are created; the rest are `deferred` (no issue.get, no write) and the caller keeps its poll state so the next run reads them again.
    -> {created: [(ticket, rev)], exists: [ticket], not_checked: [text], deferred: [ticket], transient: bool} (transient = a read or write failed: the caller keeps its poll state so the event is read again)."""
    res = {"created": [], "exists": [], "not_checked": [], "deferred": [], "transient": False}
    for t, ev in creates:
        if len(res["created"]) >= max_creates:
            res["deferred"].append(t)
            continue
        try:
            title = title_of(get_title(t), t)
        except Exception as e:      # noqa: BLE001
            res["not_checked"].append("NOT CHECKED: ticket %s: issue.get raised %s" % (t, type(e).__name__))
            res["transient"] = True
            continue
        why = None
        if title is None and stored_title is not None:      # row 2241: the second source, the fresh stored copy
            try:
                title, why = stored_title(t)
            except Exception:      # noqa: BLE001
                title, why = None, "not read"
            if title is not None and not _title_ok(title):
                title, why = None, "no title"
        if title is None:
            res["not_checked"].append("NOT CHECKED: ticket %s: issue.get gave no title%s" % (t, "" if stored_title is None else " (issue.get reply has no title; stored copy: %s)" % (why if isinstance(why, str) and len(why) < 40 else "not read")))
            res["transient"] = True
            continue
        clean = clean_title(title)
        if not clean:
            res["not_checked"].append("NOT CHECKED: ticket %s: issue.get gave no title" % t)      # same line as a missing title, but NOT transient: a title of only control characters never gets better, so the poll state must not be stuck on it
            continue
        row = new_row(ev, clean)
        reason = "new plan ticket %s (GitHub issue opened)" % t
        state, info = create(t, row, reason) if create is not None else create_row(kvl, t, row, reason)
        if state == "created":
            rb, info = read_back(kvl, t, row)
            if rb:      # AP6: a row that cannot be read back is NOT CHECKED, never counted as created
                res["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, rb))
                continue
            res["created"].append((t, info))
            if clean != title:      # the row IS created; the note makes the exit 2, the poll state still advances (not transient)
                res["not_checked"].append("NOT CHECKED: ticket %s: title changed (control characters removed / cut to 256)" % t)
        elif state == "exists":
            res["exists"].append(t)
            if info is None and create is not None:      # Dum-E noop: read the stored row for the row 2182 incomplete flag
                _s, info = existing_info(kvl, t)
                if _s == "not_checked":
                    res["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, info))
                    info = None
            if isinstance(info, dict) and info.get("incomplete"):      # row 2182 (read 11:55): a stored row that lacks keys is told, never taken as a clean existing row
                res["not_checked"].append("NOT CHECKED: ticket %s: the stored row exists but is incomplete (missing keys); it was not changed" % t)
        else:
            res["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, info))
            res["transient"] = True
    return res
