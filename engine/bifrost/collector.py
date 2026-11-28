"""W3-2 collector: GitHub facts -> engine events. It RETURNS the events (and hands each to `emit` when given); it writes no ledger and calls no network.
Input: webhook-shaped items {"event": <github event>, "delivery": <id>, "payload": {...}}.
Events: TICKET_CREATED (+ body_hash), BODY_CHANGED (an edit of a plan issue that has a five-item section; evidence = its hash), ISSUE_CLOSED, READY_FOR_QA, CI_RESULT, MERGED, PR_REVERTED, HEAD_CHANGED, TAG_CREATED, RELEASE_PUBLISHED.
Event id = "github:" + an id taken from the fact (never the delivery id), so the same fact twice is one event. The actor is the login, never typed.
outside_pipeline: a merge, release, tag or force-push by a login that is not a pipeline actor. A malformed item is listed in `skipped` and the stream goes on."""
import re
from datetime import datetime, timedelta, timezone

from .ready import five_items_hash  # noqa: E402

PIPELINE_ACTORS = ("mergify[bot]", "github-actions[bot]")
DUBAI = timezone(timedelta(hours=4))
_ROW = re.compile(r"(?:^|[^A-Za-z0-9])row[-\s:#]*(\d+)", re.I)
_REVERTS = re.compile(r"reverts?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", re.I)
_REVERT_BRANCH = re.compile(r"^revert-(\d+)")
_PASS, _FAIL = ("success",), ("failure", "timed_out", "action_required", "startup_failure")


def dubai(t):
    """GitHub stamp (text, any offset) or epoch seconds -> Dubai time with +04:00."""
    if isinstance(t, bool) or not isinstance(t, (str, int)):
        raise TypeError("time")
    d = datetime.fromtimestamp(t, timezone.utc) if isinstance(t, int) else datetime.fromisoformat(re.sub(r"\.\d+", "", t.replace("Z", "+00:00")))
    return d.astimezone(DUBAI).isoformat() if d.tzinfo else d.replace(tzinfo=timezone.utc).astimezone(DUBAI).isoformat()


def need(v, kind):
    """v when it has the type asked for (a non-empty text, or a whole number above 0), else TypeError: a wrong shape is a malformed item."""
    if kind is int and (type(v) is not int or v <= 0) or kind is str and (not isinstance(v, str) or not v.strip()):
        raise TypeError("shape")
    return v


def row_of(*texts):
    return next((m.group(1) for m in (_ROW.search(t or "") for t in texts) if m), None)


class Collector:
    def __init__(self, emit=None, plan_repo=None):
        self.emit, self.plan_repo = emit, plan_repo      # plan_repo: the "owner/name" whose new issues are tickets
        self.seen, self.pr_row = set(), {}      # event ids already produced; PR number -> row
        self.skipped = []                       # (event, delivery, error type) of every item that was not a readable fact
        self.dropped = []                       # (event, action) of every readable item that is NOT a fact by ruling (labels, assignments, review decisions, edits with no five-item section)

    def ingest(self, item):
        """-> the new events this item gives (a list, often empty); never raises."""
        try:
            h = {"pull_request": self._pr, "check_run": self._check, "push": self._push, "issues": self._issue, "release": self._release}.get(item["event"])
            events = h(item["payload"]) if h else []
        except Exception as e:      # noqa: BLE001  (the item is listed, the stream goes on)
            ok = isinstance(item, dict)
            self.skipped.append((item.get("event") if ok else None, item.get("delivery") if ok else None, type(e).__name__))
            return []
        events = [e for e in events if e["event_id"] not in self.seen]
        for e in events:
            self.seen.add(e["event_id"])
            if self.emit:
                self.emit(e)
        return events

    @staticmethod
    def _ev(source_id, name, actor, when, ticket=None, head=None, result="not checked", evidence=None, outside=False, **more):
        return dict(event_id="github:" + source_id, source="github", source_id=source_id, name=name, ticket=ticket, head_sha=head, actor=need(actor, str),
                    time=dubai(when), result=result, evidence=evidence, outside_pipeline=outside, **more)

    def _issue(self, p):
        i, act = p["issue"], p["action"]
        if p["repository"]["full_name"] != self.plan_repo or "pull_request" in i:
            return []
        n, who = need(i["number"], int), p["sender"]["login"]
        if act == "opened":
            return [self._ev("issue:%d:opened" % n, "TICKET_CREATED", who, i["created_at"], ticket=str(n), result="pass", evidence=i.get("html_url"), body_hash=five_items_hash(i.get("body") or ""))]
        if act == "edited":      # the five-item section is the only part that counts; whether it CHANGED is the feed's call (it holds the ledger's last hash)
            h = five_items_hash(i.get("body") or "")
            if h is None:
                self.dropped.append(("issues", "edited without a five-item section"))
                return []
            return [self._ev("issue:%d:body:%s:%s" % (n, h[:12], dubai(i["updated_at"])), "BODY_CHANGED", who, i["updated_at"], ticket=str(n), evidence=h, body_hash=h)]
        if act == "closed":      # a hand act: a fact, not an engine event
            when = i.get("closed_at") or i["updated_at"]
            return [self._ev("issue:%d:closed:%s" % (n, dubai(when)), "ISSUE_CLOSED", who, when, ticket=str(n), result="pass", evidence=i.get("html_url"))]
        if act == "reopened":      # a hand act, a fact like the close: it cancels the earlier close for the drift check
            when = i.get("updated_at") or i["created_at"]
            return [self._ev("issue:%d:reopened:%s" % (n, dubai(when)), "ISSUE_REOPENED", who, when, ticket=str(n), result="pass", evidence=i.get("html_url"))]
        self.dropped.append(("issues", act))      # labeled, unlabeled, assigned, ...: dropped by ruling
        return []

    def _pr(self, p):
        pr, act = p["pull_request"], p["action"]
        n, head, branch = need(pr["number"], int), need(pr["head"]["sha"], str), pr["head"]["ref"]
        title, rev = pr.get("title"), bool(_REVERT_BRANCH.match(branch or "")) or (pr.get("title") or "").startswith("Revert ")
        if not rev and row_of(branch, title):
            self.pr_row[n] = row_of(branch, title)
        if act == "ready_for_review":
            return [self._ev("pr:%d:ready:%s:%s" % (n, head, dubai(pr["updated_at"])), "READY_FOR_QA", p["sender"]["login"], pr["updated_at"], ticket=self.pr_row.get(n),
                             head=head, evidence=pr.get("html_url"))]
        if act != "closed" or pr.get("merged") is not True:
            self.dropped.append(("pull_request", act))      # labels, review decisions, mergeable_state: dropped by ruling
            return []
        by, sha, sid = pr["merged_by"]["login"], need(pr["merge_commit_sha"], str), "pr:%d:merged:%s" % (n, pr["merge_commit_sha"])
        out = dict(head=head, result="pass", outside=by not in PIPELINE_ACTORS)
        if not rev:
            return [self._ev(sid, "MERGED", by, pr["merged_at"], ticket=self.pr_row.get(n) or row_of(branch, title), evidence=sha, pr=n, **out)]
        m = _REVERTS.search(pr.get("body") or "") or _REVERT_BRANCH.match(branch or "")      # the revert names the PR it undoes; its row is that PR's row
        orig = int(m.group(1)) if m else None
        return [self._ev(sid, "PR_REVERTED", by, pr["merged_at"], ticket=self.pr_row.get(orig) or row_of(branch, title, pr.get("body")), evidence=pr.get("html_url"),
                         revert_pr=n, reverted_pr=orig, **out)]

    def _check(self, p):
        c = p["check_run"]
        if c["status"] != "completed":
            return []
        run, head, prs = need(c["id"], int), need(c["head_sha"], str), c.get("pull_requests") or []
        res = "pass" if c["conclusion"] in _PASS else "fail" if c["conclusion"] in _FAIL else "not checked"
        return [self._ev("check_run:%d" % run, "CI_RESULT", p["sender"]["login"], c["completed_at"], ticket=self.pr_row.get(prs[0]["number"]) if prs else None, head=head,
                         result=res, evidence=c.get("html_url"), check=need(c["name"], str), run_id=run)]

    def _push(self, p):
        ref, after = need(p["ref"], str), need(p["after"], str)
        actor, when = (p.get("sender") or p["pusher"])["login" if p.get("sender") else "name"], p["repository"]["pushed_at"]
        if p.get("deleted"):
            return []
        if ref.startswith("refs/tags/"):
            return [self._ev("tag:%s:%s" % (ref[10:], after), "TAG_CREATED", actor, when, head=after, evidence=ref[10:], outside=actor not in PIPELINE_ACTORS)]
        if ref.startswith("refs/heads/") and ref != "refs/heads/main":
            forced = p.get("forced") is True      # a force-push is a hand act
            return [self._ev("push:%s:%s" % (ref, after), "HEAD_CHANGED", actor, when, ticket=row_of(ref[11:]), head=after, evidence=after, outside=forced,
                             previous_head=p.get("before"), forced=forced)]
        return []

    def _release(self, p):
        r = p["release"]
        if p["action"] != "published" or r.get("draft"):
            return []
        who, tag = p["sender"]["login"], need(r["tag_name"], str)
        return [self._ev("release:%s:%s" % (tag, r["id"]), "RELEASE_PUBLISHED", who, r["published_at"], head=r.get("target_commitish"), result="pass", evidence=tag,
                         outside=who not in PIPELINE_ACTORS)]
