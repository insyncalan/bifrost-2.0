"""P9b S4-S6: the live reads as adapters behind an injected transport. This module holds no credential and makes no call: the caller (Dum-E's hourly script) builds the
EtagPoller / the two board readers. An unread answer is never 'nothing new': it is None or a NOT CHECKED line."""
from datetime import datetime, timezone

from .collector import QUEUE_LABEL, Collector, NotChecked, dume_pr_item, rest_pr_item

UNKNOWN_HOURS = 3        # mergeable_state still "unknown" after this many hours: a NOT CHECKED line, never "clean"
_KINDS = {"PullRequestEvent": "pull_request", "IssuesEvent": "issues", "ReleaseEvent": "release"}


def named(e):
    """an exception as a NOT CHECKED text: `ClassName: message`, so an empty message (KeyError()) still names what went wrong."""
    return "%s: %s" % (type(e).__name__, e)


def _queued(pr):
    return pr.get("state") == "open" and any(l.get("name") == QUEUE_LABEL for l in pr.get("labels") or [])


def mergeable_items(poller, repo, prs, hour, state, dume_get=None):
    """S4. prs: the open PRs from the list read (they do not carry mergeable_state); each queued one gets ONE pulls/N read. state: {pr number: {"since": hour, "head"}} of PRs
    still unknown, kept by the caller between hours. -> {"items": webhook-shaped PR items for the collector (dirty ones become MERGE_CONFLICT there), "lines": drift-log lines}.
    dume_get(repo, n) -> the flat Dum-E pr.get detail (raises or gives None when not read): opt-in source in place of the REST read, read through collector.dume_pr_item; same results."""
    items, lines = [], []
    for pr in prs:
        if not _queued(pr):
            continue
        n = pr.get("number")
        try:
            if dume_get is None:
                body = poller.get("/repos/%s/pulls/%s" % (repo, n))
            else:
                try:
                    if not (isinstance(n, int) and not isinstance(n, bool) and n >= 1):
                        raise NotChecked("no PR number")
                    detail = dume_get(repo, n)
                    if not isinstance(detail, dict) or detail.get("number") != n:
                        raise NotChecked("no pr detail for this PR")
                    body = dume_pr_item(detail)["payload"]["pull_request"]
                except NotChecked:
                    raise
                except Exception as e:      # the Dum-E path only, any failure of the read (a pass is never the answer); the REST path catches NotChecked alone, as on main
                    raise NotChecked(named(e))
        except NotChecked as e:
            lines.append({"key": "not-checked:read:%s:%s" % (n, hour), "line": "NOT CHECKED: PR %s could not be read (%s), no conflict check this hour" % (n, e)})
            continue
        if body is None:                       # 304: the PR is as it was; a PR that was unknown is still unknown
            ms, body = ("unknown" if n in state else None), None
        else:
            ms = body.get("mergeable_state")
        if ms == "dirty" and body is not None:
            items.append(rest_pr_item(body))
        if ms == "unknown":
            head = ((body or pr).get("head") or {}).get("sha")
            first = state.setdefault(n, {"since": hour, "head": head})
            if hour - first["since"] >= UNKNOWN_HOURS:
                lines.append({"key": "not-checked:mergeable:%s:%s" % (n, first["head"]),
                              "line": "NOT CHECKED: mergeable_state of PR %s still unknown after %s hours, no conflict check" % (n, hour - first["since"])})
        else:
            state.pop(n, None)
    return {"items": items, "lines": lines}


def _epoch(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def github_facts(poller, repos, since, pages=3, plan_repo="insyncalan/clark-plan"):
    """S5. The Events API of each repo (newest first, ETag), events at or after `since` (epoch) -> collector facts, oldest first; None when any read failed (not checked).
    A 304 on the first page is 'nothing new' for that repo. After an outage the caller passes a fresh poller (an old ETag would answer 304 for events never read)."""
    found = []
    for repo in repos:
        for page in range(1, pages + 1):
            try:
                body = poller.get("/repos/%s/events?per_page=100&page=%s" % (repo, page))
            except NotChecked:
                return None
            if body is None or not body:
                break
            for ev in body:
                if _epoch(ev["created_at"]) >= since and ev.get("type") in _KINDS:
                    found.append((_epoch(ev["created_at"]), {"event": _KINDS[ev["type"]], "delivery": "event:%s" % ev.get("id"),
                                  "payload": dict(ev.get("payload") or {}, repository={"full_name": repo}, sender=ev.get("actor"))}))
            if len(body) < 100 or _epoch(body[-1]["created_at"]) < since:
                break
            if page == pages:      # the last page we read is full and still inside the window: events we never read -> not checked, never a silent cut
                return None
    facts = []
    c = Collector(facts.append, plan_repo=plan_repo)
    for _, item in sorted(found, key=lambda x: x[0]):
        c.ingest(item)
    return facts


def board_read(graphql, rest):
    """S6. graphql() and rest() each return project #3 cards [{"number", "title", "status", "release"}] or raise. GraphQL first, REST only when it failed; both failed -> None
    (the drift check says NOT CHECKED). The ticket is the card's content issue number (clark-plan #N = ledger row N, Wanda 27-11 09:55); a card with no whole issue number
    (a draft, a pull request, anything the query did not match) is not a ticket. The 'Row N' in a title is not read."""
    try:
        nodes = graphql()
    except Exception:
        try:
            nodes = rest()
        except Exception:
            return None
    out = {}
    for n in nodes:
        num = n.get("number")
        t = str(num) if isinstance(num, int) and not isinstance(num, bool) and num > 0 else None
        if t and t not in out:
            out[t] = {"status": n.get("status"), "release": n.get("release")}
    return out
