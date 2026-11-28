"""P9b S4-S6: the live reads as adapters behind an injected transport. This module holds no credential and makes no call: the caller (Dum-E's hourly script) builds the
EtagPoller / the two board readers. An unread answer is never 'nothing new': it is None or a NOT CHECKED line."""
from datetime import datetime, timezone

from .collector import _DRAFT_TITLE, QUEUE_LABEL, Collector, NotChecked, _SHA40, dume_pr_item, rest_pr_item

UNKNOWN_HOURS = 3        # mergeable_state still "unknown" after this many hours: a NOT CHECKED line, never "clean"
_KINDS = {"PullRequestEvent": "pull_request", "IssuesEvent": "issues", "ReleaseEvent": "release"}


def _queued(pr):
    return pr.get("state") == "open" and any(l.get("name") == QUEUE_LABEL for l in pr.get("labels") or [])


def head_items(c, repo, prs, saved):
    """P9a-14. The open PRs of the list read (prs) are handed to the collector c as rest_pr_item reads, so a PR whose head moved since the saved heads gives PR_HEAD_CHANGED (the collector's rule).
    Call it BEFORE mergeable_items, on the same c. saved: {"<pr>": sha} of the last hour (anything else is taken as none). A PR that is not open, is merged, or is a merge-queue draft is not read and not kept;
    a head that is not 40 hex is a NOT CHECKED line and keeps its saved head. -> {"items": the items handed on, "lines": NOT CHECKED lines, "heads": {"<pr>": sha} to save when the whole list was read}."""
    saved = saved if isinstance(saved, dict) else {}
    for k, v in saved.items():
        if str(k).isdigit() and isinstance(v, str) and _SHA40.fullmatch(v):
            c.pr_head[int(k)] = v
    items, lines, heads = [], [], {}
    for pr in prs:
        n, ref = pr.get("number"), (pr.get("head") or {}).get("ref")
        if type(n) is not int or n < 1 or pr.get("state") != "open" or pr.get("merged") or pr.get("merged_at"):
            continue
        if str(ref or "").startswith("mergify/merge-queue/") and _DRAFT_TITLE.match(str(pr.get("title") or "")):
            continue
        sha = (pr.get("head") or {}).get("sha")
        if not (isinstance(sha, str) and _SHA40.fullmatch(sha)):
            lines.append({"key": "not-checked:head:%s:%s" % (repo, n), "line": "NOT CHECKED: head of PR %s in %s is not a whole sha, no head check this hour" % (n, repo)})
            if isinstance(saved.get(str(n)), str) and _SHA40.fullmatch(saved[str(n)]):
                heads[str(n)] = saved[str(n)]
            continue
        item = rest_pr_item(pr)
        c.ingest(item)
        items.append(item)
        heads[str(n)] = sha
    return {"items": items, "lines": lines, "heads": heads}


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
                    detail = dume_get(repo, n)
                    if not isinstance(detail, dict):
                        raise NotChecked("no pr detail")
                    body = dume_pr_item(detail)["payload"]["pull_request"]
                except (OSError, ValueError, KeyError) as e:      # the Dum-E path only; the REST path catches NotChecked alone, as on main
                    raise NotChecked(e)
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
