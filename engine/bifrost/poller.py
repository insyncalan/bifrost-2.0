"""W9-4b: event delivery without Keeper. The poller reads the repo's GitHub Events API through ONE Dum-E READ op (events.list: payload {repo, etag?, page}; reply {status 200|304, etag, poll_interval, items, next_page}),
turns each new event into the webhook-shaped item the Collector takes ({"event", "delivery", "payload"}) and hands it to `ingest` (Collector.ingest). Collector and ledger are unchanged.
Pure: `fetch` and `ingest` are given; no network, no clock, no file here. State is a dict {"etag", "last_id"} the caller keeps; it moves ONLY after every new item of the poll was handed on, so a failed poll is
re-read, never lost. DELIVERY IS AT-LEAST-ONCE: the caller hands the events on FIRST and saves the state AFTER, so a crash between the two repeats events, never loses them (the Collector and the ledger drop an event id they already have).
Result of poll_once: {"status": "ok"|"unchanged"|"primed"|"gap"|"ahead"|"reset"|"refused"|"not_checked", "new", "mapped", "skipped": [(type, id)], "why"}. not_checked = the read failed or a page was not readable: state unchanged, never "no change". ahead (row 2335) = the saved last_id is ABOVE the newest id on page 1: a wrong cursor, never reachable. Named stop, nothing handed on, state untouched; --reset-cursor (reset=True) moves it once to the newest id seen (status reset).
gap (row 2237) = more pages existed than MAX_PAGES, or the list is a FULL window (max_pages x 30 = 300 events) with no next page, and the last event seen was not reached: events may be missed (a list that ENDS short of a full window without it is ok: all that exists was read; a 200 with no items is unchanged). A gap is a NAMED STOP: nothing is handed on, the state is NOT moved (old last_id and etag kept), the result carries old_id, newest_id and oldest_id; the same gap comes back every run until ONE explicit poll_once(..., reset=True): that moves last_id to newest_id (and the etag), hands nothing on, status "reset". reset=True when there is no gap is status "refused", nothing handed on, state not moved. A saved last_id that is not a plain non-negative int below 10**15 (a bool, a string, a negative, a huge number) is not_checked.
MAPPED (PullRequestEvent, IssuesEvent, ReleaseEvent, PushEvent): the sender is the event's actor, the repository its repo name, created_at stands in for pushed_at. NOT MAPPED, listed in `skipped`: any other type. An event whose repo is not the repo argument is counted in `other_repo` and not handed on.
413: a too-large reply is a dict with status 413 OR the real client's failure shape {status "failed", detail {error "... page too large ..."}} (case-insensitive; no numeric 413 exists in the real client: tools/poll_events.dume_fetch hands that failure on as status 413). It is asked again at per_page 10, then 5, then 1 (fetch gets per_page as a 4th argument ONLY after a 413); restart page (N-1)*old/new+1; a 413 at per_page 1 = not_checked, nothing handed on.
Real reply seen 28-11 (first real run, tower): detail {status 200, etag, poll_interval 60, items: 30 raw events, next_page 2}; events.list returns 30 per page, a page over 600000 bytes is a failed read (not_checked). Still NOT CHECKED against a real reply (tests use fixtures written from the documented Events API shapes; the first real events.list call is the check): (1) check_run is not an Events API type, so CI_RESULT does not come from here
(commit.checks per open head is the other read); (2) a PushEvent has no `forced` flag, so a force-push is not seen as one; (3) a tag created without a release is a CreateEvent (ref_type tag, no sha): not mapped;
(4) the pull_request object of a PullRequestEvent may lack merged_by / merge_commit_sha: the Collector then lists the item in its own `skipped` and NO MERGED event is made: that merge is LOST from the feed (the daily drift check shows it); a test pins this."""
import hashlib
import re

MAX_CURSOR = 10 ** 15      # a saved last_id above this is not an event id (real ids are about 10 digits)
SEEN_CAP = 2000      # defect (17-12): the seen-set keeps the newest 2000 processed event ids
MAX_PAGES = 10      # 10 pages of 30 events = the Events API window of 300
PAGE_SIZE = 30      # the events.list default per_page; a poll that never gets a 413 never sends per_page
LADDER = (30, 10, 5, 1)      # after a 413 (page over 600000 bytes) the same events are asked again at the next size down
AHEAD_LINE = "NOT CHECKED: events.list cursor ahead: last_id %d is above the newest id %d seen, nothing created, the cursor is kept; to move it once: --kv --apply --reset-cursor REASON"      # row 2335
KEY_OK = re.compile(r"^[A-Za-z0-9_.:-]{1,120}\Z")      # what Dum-E accepts in a request key (letters, digits, - _ . :)


def dume_key(prefix, *parts):
    """A Dum-E request key: prefix + ':' + a hash of the parts. A repo name has '/', an ETag has '/' and quotes (W/"abc"): none of that may reach the key. The same parts give the same key."""
    key = "%s:%s" % (prefix, hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16])
    if not KEY_OK.match(key):
        raise ValueError("not a valid Dum-E key: %r" % prefix)
    return key


def too_large(r):
    """True when a reply says the page was over the reply size: a dict with status 413, or status 'failed' whose detail.error contains 'page too large' (any case). Nothing else counts."""
    if not isinstance(r, dict):
        return False
    if r.get("status") == 413:
        return True
    d = r.get("detail")
    return r.get("status") == "failed" and isinstance(d, dict) and isinstance(d.get("error"), str) and "page too large" in d["error"].lower()


def _num(i):
    return int(i) if isinstance(i, str) and i.isascii() and i.isdigit() else None      # ASCII digits only (str.isdigit accepts "\u00b2")


IGNORED_TYPES = ("IssueCommentEvent", "PullRequestReviewEvent", "PullRequestReviewCommentEvent", "WatchEvent", "ForkEvent", "CreateEvent", "DeleteEvent")      # 2259: types no fact comes from, counted as ignored (not as an unreadable source)


def map_event(ev):
    """One Events API object -> a webhook-shaped item, or None when the type is not mapped or the object is not readable."""
    if not isinstance(ev, dict) or not isinstance(ev.get("payload"), dict) or not isinstance(ev.get("actor"), dict) or not isinstance(ev.get("repo"), dict):
        return None
    kind, p, who, repo = ev.get("type"), ev["payload"], {"login": ev["actor"].get("login")}, {"full_name": ev["repo"].get("name")}
    delivery = str(ev.get("id"))
    if kind == "PullRequestEvent":
        body = {"action": p.get("action"), "pull_request": p.get("pull_request"), "sender": who, "repository": repo, "created_at": ev.get("created_at")}      # row 2345: the event time, for an opened PR whose pr.get failed
        return {"event": "pull_request", "delivery": delivery, "payload": body}
    if kind == "IssuesEvent":
        return {"event": "issues", "delivery": delivery, "payload": {"action": p.get("action"), "issue": p.get("issue"), "label": p.get("label"), "sender": who, "repository": repo}}
    if kind == "ReleaseEvent":
        return {"event": "release", "delivery": delivery, "payload": {"action": p.get("action"), "release": p.get("release"), "sender": who, "repository": repo}}
    if kind == "PushEvent":
        return {"event": "push", "delivery": delivery, "payload": {"ref": p.get("ref"), "before": p.get("before"), "after": p.get("head"), "sender": who,
                                                                  "repository": dict(repo, pushed_at=ev.get("created_at"))}}
    return None


def poll_once(fetch, repo, state, ingest, max_pages=MAX_PAGES, prime=True, reset=False):
    """One poll. fetch(repo, etag, page) -> the reply dict or None (a failed read); ingest(item) is called for each new item, oldest first.
    PRIME (default): a first poll with no last_id hands nothing on; it only records the newest id and the etag (status "primed") so history is not replayed; start from an id with state[\"last_id\"] = N, or prime=False."""
    etag, last = state.get("etag"), state.get("last_id")
    if last is not None and (type(last) is not int or not 0 <= last <= MAX_CURSOR):
        return _res("not_checked", why="the saved last_id is not a plain number (a bool, text, a negative or a huge value)")
    seen_raw = state.get("seen")
    seen_mode = seen_raw is not None      # defect (17-12): GitHub event ids are NOT monotonic across event types; one outlier id lifted max-id cursors above every real event. A state with a "seen" list takes every event of the window whose id is not in it; last_id is kept only for readers of the old key.
    if seen_mode and (not isinstance(seen_raw, list) or any(type(i) is not int or i < 0 for i in seen_raw)):
        return _res("not_checked", why="the saved seen list is not a list of plain numbers")
    seen_set = set(seen_raw) if seen_mode else set()
    page, got, first_etag, reached, truncated = 1, [], None, False, False
    per = PAGE_SIZE      # the size in use; it only goes down, and only after a 413, for the rest of the poll
    while page and page <= max_pages * PAGE_SIZE // per:      # the window is max_pages x 30 EVENTS, so a smaller page size gets more pages
        if per == PAGE_SIZE:
            r = fetch(repo, etag if page == 1 else None, page)
        else:
            r = fetch(repo, etag if page == 1 else None, page, per)
        if too_large(r):
            if per == 1:
                return _res("not_checked", why="events.list read failed (page %s): page too large at per_page 1" % page)
            smaller = LADDER[LADDER.index(per) + 1]
            page, per = (page - 1) * per // smaller + 1, smaller      # the same events, at the new size
            continue
        if not isinstance(r, dict) or r.get("status") not in (200, 304):
            return _res("not_checked", why="events.list read failed (page %s)" % page)
        if r["status"] == 304:
            if page == 1:
                return _res("unchanged")
            return _res("not_checked", why="a 304 on page %s" % page)
        items = r.get("items")
        if not isinstance(items, list) or any(not isinstance(i, dict) or _num(i.get("id")) is None for i in items):
            return _res("not_checked", why="a page with an event that has no numeric id (page %s)" % page)
        if page == 1:
            first_etag = r.get("etag") if isinstance(r.get("etag"), str) else None
        got += items
        if seen_mode:
            if items and all(_num(i["id"]) in seen_set for i in items):      # a whole page already processed: everything older was too
                reached = True
                break
        elif last is not None and any(_num(i["id"]) <= last for i in items):
            reached = True
            break
        nxt = r.get("next_page")
        page = nxt if isinstance(nxt, int) and not isinstance(nxt, bool) and nxt > page else 0
        truncated = bool(page) and page > max_pages * PAGE_SIZE // per
    ids = [_num(i["id"]) for i in got]
    if seen_mode:
        return _poll_seen(state, got, seen_raw, seen_set, reached, truncated, first_etag, repo, ingest, max_pages, reset)
    if last is not None and ids and last > max(ids):      # row 2335: the saved cursor is ABOVE every real id of page 1 (newest first): it is a wrong state, not a gap, and no event would ever be handed on. A NAMED stop, no silent clamp (Romanoff WO-M69052): nothing handed on, the state is not touched; one explicit --reset-cursor moves it to the newest id seen
        if reset:
            state["etag"], state["last_id"] = first_etag, max(ids)
            return _res("reset", why="last_id %d is above the newest id %d" % (last, max(ids)), old_id=last, newest_id=max(ids), oldest_id=min(ids))
        return _res("ahead", why=AHEAD_LINE % (last, max(ids)), old_id=last, newest_id=max(ids), oldest_id=min(ids))
    full = len(got) >= max_pages * PAGE_SIZE      # a FULL window (300 events) with no next page: the list may be cut by the API itself (row 2237 rework), older events cannot be told from missing ones
    gap = last is not None and not reached and (truncated or full) and bool(got)
    if gap:      # a NAMED stop: nothing handed on, the cursor and etag are kept unless this call is the one explicit reset
        ids = [_num(i["id"]) for i in got]
        if reset:
            state["etag"], state["last_id"] = first_etag, max(ids)
        return _res("reset" if reset else "gap", why="last_id %d is not in the last %d events" % (last, max_pages * PAGE_SIZE), old_id=last, newest_id=max(ids), oldest_id=min(ids))
    if reset:
        return _res("refused", why="--reset-cursor given but there is no gap")
    if last is None and prime:
        ids = [_num(i["id"]) for i in got]
        state["etag"] = first_etag
        if ids:
            state["last_id"] = max(ids)
            state["seen"] = sorted(ids)[-SEEN_CAP:]      # a new state starts in seen-set mode
        return _res("primed")
    new = sorted({_num(i["id"]): i for i in got if last is None or _num(i["id"]) > last}.items())
    skipped, mapped, other, ignored = [], 0, 0, 0
    for n, ev in new:
        if isinstance(ev.get("repo"), dict) and ev["repo"].get("name") != repo:      # an event of another repo is not this stream's: counted, not handed on
            other += 1
            continue
        item = map_event(ev)
        if item is None:
            skipped.append((ev.get("type"), str(n)))
            if ev.get("type") in IGNORED_TYPES:
                ignored += 1
            continue
        ingest(item)
        mapped += 1
    state["etag"] = first_etag
    if new:
        state["last_id"] = new[-1][0]
    if last is not None and not got:
        return _res("unchanged")      # a 200 with no items: nothing new
    return dict(_res("ok", new=len(new), mapped=mapped, skipped=skipped, other_repo=other), ignored=ignored)


def _poll_seen(state, got, seen_raw, seen_set, reached, truncated, first_etag, repo, ingest, max_pages, reset):
    """Seen-set mode: hand on every event of the window whose id is not in state["seen"], oldest first (the list is newest first); then add their ids (capped). A non-empty seen that the window never reached (a full window or more pages than allowed, no page fully seen) is a gap, as before. An EMPTY seen is a deliberate fresh start: the whole window is handed on (the Collector and the ledger drop ids they already have)."""
    ids = [_num(i["id"]) for i in got]
    full = len(got) >= max_pages * PAGE_SIZE
    if seen_raw and not reached and (truncated or full) and got:
        old_id = state.get("last_id") or 0      # read BEFORE the reset moves it (Hawkeye CHANGES: the log showed old_id == newest_id)
        if reset:
            state["etag"], state["last_id"], state["seen"] = first_etag, max(ids), sorted(set(ids) | seen_set)[-SEEN_CAP:]
            return _res("reset", why="no page of the last %d events was fully seen" % (max_pages * PAGE_SIZE), old_id=old_id, newest_id=max(ids), oldest_id=min(ids))
        return _res("gap", why="no page of the last %d events was fully seen" % (max_pages * PAGE_SIZE), old_id=old_id, newest_id=max(ids), oldest_id=min(ids))
    if reset:
        return _res("refused", why="--reset-cursor given but there is no gap")
    new, ordered = {}, []
    for ev in reversed(got):
        n = _num(ev["id"])
        if n not in seen_set and n not in new:
            new[n] = ev
            ordered.append(n)
    skipped, mapped, other, ignored = [], 0, 0, 0
    for n in ordered:
        ev = new[n]
        if isinstance(ev.get("repo"), dict) and ev["repo"].get("name") != repo:
            other += 1
            continue
        item = map_event(ev)
        if item is None:
            skipped.append((ev.get("type"), str(n)))
            if ev.get("type") in IGNORED_TYPES:
                ignored += 1
            continue
        ingest(item)
        mapped += 1
    state["etag"] = first_etag
    if ordered:
        state["seen"] = (list(seen_raw) + ordered)[-SEEN_CAP:]
        state["last_id"] = max(ordered)      # kept for old readers only, never used to filter
    if not got:
        return _res("unchanged")
    return dict(_res("ok", new=len(ordered), mapped=mapped, skipped=skipped, other_repo=other), ignored=ignored)


def _res(status, new=0, mapped=0, skipped=(), why="", other_repo=0, old_id=None, newest_id=None, oldest_id=None):
    return {"status": status, "new": new, "mapped": mapped, "skipped": list(skipped), "why": why, "other_repo": other_repo, "old_id": old_id, "newest_id": newest_id, "oldest_id": oldest_id}
