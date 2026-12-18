"""W3-2 collector: GitHub facts -> engine events. It RETURNS the events (and hands each to `emit` when given); it writes no ledger and calls no network.
Input: webhook-shaped items {"event": <github event>, "delivery": <id>, "payload": {...}}.
Events: MERGE_QUEUED (the queue label), MERGE_FAILED (Mergify's queue check red), RELEASE_CHECK_PASSED / RELEASE_CHECK_FAILED (a release_check item), TICKET_CREATED (+ body_hash), BODY_CHANGED (an edit of a plan issue that has a five-item section; evidence = its hash), ISSUE_CLOSED, PR_OPENED, READY_FOR_QA, CI_RESULT, MERGED, PR_REVERTED, HEAD_CHANGED, TAG_CREATED, RELEASE_PUBLISHED.
Event id = "github:" + an id taken from the fact (never the delivery id), so the same fact twice is one event. The actor is the login, never typed.
outside_pipeline: a merge, release, tag or force-push by a login that is not a pipeline actor. A malformed item is listed in `skipped` and the stream goes on."""
import re
from datetime import datetime, timedelta, timezone

from .ready import five_items_hash  # noqa: E402

MERGIFY = "mergify[bot]"
PIPELINE_ACTORS = (MERGIFY, "github-actions[bot]")
QUEUE_LABEL = "queue"
PLAN_LABEL = "Bifrost 2.0"      # 2259: the plan-repo label that makes an issue a ticket
DUBAI = timezone(timedelta(hours=4))
_ROW = re.compile(r"(?:^|[^A-Za-z0-9])row[-\s:#]*([0-9]+)", re.I)
ALLOWED_AUTHOR = "insyncalan"      # row 2042: the only PR author whose PR is attributed to a ticket
MAX_CLAIM_LINES = 10      # row 2042 ruling (c): at most this many claim lines, then one "k more" line
REQUIRED_CHECK = "engine"        # row 2042: the only check whose result is a CI_RESULT
_TITLE_ROW = re.compile(r"(?<!\w)Row ([1-9][0-9]{0,6})(?!\w)")      # row 2398: "Row N" in a PR title (N ASCII digits, a whole word)
_BRANCH_ROW = re.compile(r"row-([1-9][0-9]{0,6})\Z")      # row 2042: a branch named exactly row-<digits>
_REVERTS = re.compile(r"reverts?\s+(?:[\w.-]+/[\w.-]+)?#([0-9]+)", re.I)
_REVERT_BRANCH = re.compile(r"^revert-([0-9]+)")
_PASS, _FAIL = ("success",), ("failure", "timed_out", "action_required", "startup_failure")


def dubai(t):
    """GitHub stamp (text, any offset) or epoch seconds -> Dubai time with +04:00."""
    if isinstance(t, bool) or not isinstance(t, (str, int)):
        raise TypeError("time")
    d = datetime.fromtimestamp(t, timezone.utc) if isinstance(t, int) else datetime.fromisoformat(re.sub(r"\.[0-9]+", "", t.replace("Z", "+00:00")))
    return d.astimezone(DUBAI).isoformat() if d.tzinfo else d.replace(tzinfo=timezone.utc).astimezone(DUBAI).isoformat()


def need(v, kind):
    """v when it has the type asked for (a non-empty text, or a whole number above 0), else TypeError: a wrong shape is a malformed item."""
    if kind is int and (type(v) is not int or v <= 0) or kind is str and (not isinstance(v, str) or not v.strip()):
        raise TypeError("shape")
    return v


_MASKED = re.compile(r"^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\1[`~]*[ \t]*$|\Z)|(`{1,6})(?!`)(?:(?!\n[ \t]*\n).){0,500}?(?<!`)\2(?!`)|<!--.*?(?:-->|\Z)|^[ \t]*>[^\n]*", re.S | re.M)


def link_of(plan_repo, text):
    """The plan issue number a text links to ("org/plan#42" or "github.com/org/plan/issues/42"), else None. A bare #N is a PR, another repo is not the plan: never taken."""
    if not plan_repo or not text:
        return None
    text = _MASKED.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))      # row 2042: a link inside a code fence, inline code, an HTML comment or a > quote is not a claim
    m = re.search(r"(?<![\w./-])(?:https?://github\.com/)?%s(?:#|/issues/)([1-9][0-9]{0,6})(?![0-9A-Za-z_])" % re.escape(plan_repo), text)
    return m.group(1) if m else None


def row_of(*texts):
    return next((m.group(1) for m in (_ROW.search(t or "") for t in texts) if m), None)


class Collector:
    def __init__(self, emit=None, plan_repo=None):
        self.emit, self.plan_repo = emit, plan_repo      # plan_repo: the "owner/name" whose new issues are tickets
        self._claim_lines, self._other_lines, self._merged = [], [], set()      # row 2042: one line per (PR, ticket) a second PR claimed after the ticket was mapped to another PR; lines of other kinds
        self.seen, self.pr_row = set(), {}      # event ids already produced; PR number -> row
        self.skipped = []                       # (event, delivery, error type) of every item that was not a readable fact
        self.dropped = []                       # (event, action) of every readable item that is NOT a fact by ruling (labels, assignments, review decisions, edits with no five-item section)

    def ingest(self, item):
        """-> the new events this item gives (a list, often empty); never raises."""
        try:
            h = {"pull_request": self._pr, "check_run": self._check, "push": self._push, "issues": self._issue, "release": self._release, "release_check": self._release_check}.get(item["event"])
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
        if not isinstance(act, str):
            raise ValueError("the issue action is not text")
        if act == "labeled":      # 2259: GitHub can send 'labeled' for a ticket made with its label and no (or a very late) 'opened': the label Bifrost 2.0 is the ticket's entry, same event id as 'opened'
            lab = p.get("label")
            name = lab.get("name") if isinstance(lab, dict) else None
            if not isinstance(name, str) or len(name) > 200:
                raise ValueError("a labeled event without a readable label name")
            if name == PLAN_LABEL:
                act = "opened"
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

    @property
    def not_checked(self):
        """NOT CHECKED lines of the run: at most MAX_CLAIM_LINES 'claims a ticket already mapped' lines, then one 'k more' line (row 2042 ruling c), then the other lines."""
        c = self._claim_lines
        more = ["NOT CHECKED: %d more PRs claim a mapped ticket, not listed" % (len(c) - MAX_CLAIM_LINES)] if len(c) > MAX_CLAIM_LINES else []
        return c[:MAX_CLAIM_LINES] + more + list(self._other_lines)

    def _pr(self, p):
        pr, act = p["pull_request"], p["action"]
        n, head, branch = need(pr["number"], int), need(pr["head"]["sha"], str), pr["head"]["ref"]
        title, rev = pr.get("title"), bool(_REVERT_BRANCH.match(branch or "")) or (pr.get("title") or "").startswith("Revert ")
        own = self._claim(pr, branch, rev)      # row 2042: only a branch exactly row-<digits> or a plan issue link, only for the allowed author; the title and a "Row N" in the body attribute nothing (no PR payload has a ticket field: ticket 1795 Q1)
        if not rev and own:
            first = next((k for k, v in self.pr_row.items() if v == own and k != n), None)
            if n in self.pr_row:      # this PR is already mapped: a changed branch or an edited body never moves it (the first mapping is kept)
                own = self.pr_row[n]
            elif first is not None:      # the ticket is already mapped to another PR: that mapping stays, this PR gets none
                line = "NOT CHECKED: ticket %s: PR %d claims a ticket already mapped to PR %d" % (own, n, first)
                if line not in self._claim_lines:
                    self._claim_lines.append(line)
                own = None
            else:
                self.pr_row[n] = own
        if act == "labeled" and self._label(p, pr) == QUEUE_LABEL:      # the queue label is the fact that the PR is queued (design Stage 4 step 1)
            return [self._ev("pr:%d:queued:%s" % (n, head), "MERGE_QUEUED", p["sender"]["login"], pr["updated_at"], ticket=self.pr_row.get(n), head=head, result="pass", evidence=pr.get("html_url"), pr=n)]
        if act == "opened":      # row 2094: drafts included; the PR number is how the ledger row gets its pr
            when = pr.get("updated_at") or p.get("created_at")      # row 2345: the Events API object has no updated_at; tools/feed_events.py adds the pr.get fields, and the event time stands in when that read failed
            out = [self._ev("pr:%d:opened:%s" % (n, head), "PR_OPENED", p["sender"]["login"], when, ticket=self.pr_row.get(n), head=head, evidence=pr.get("html_url"), pr=n)]
            if pr.get("draft") is False:      # row 2345: a PR opened ready is ready for QA, the same as a draft turned ready (Romanoff WO-M69501)
                out.append(self._ev("pr:%d:ready:%s:%s" % (n, head, dubai(when)), "READY_FOR_QA", p["sender"]["login"], when, ticket=self.pr_row.get(n), head=head, evidence=pr.get("html_url"), pr=n))
            elif "draft" in pr and pr["draft"] is not True:      # a failed pr.get (feed_events sets draft None) or a draft that is not a boolean is never guessed ready; a payload with no draft key at all (an older source) gives PR_OPENED only, as before
                line = "NOT CHECKED: PR %d opened without a readable draft flag (pr.get failed or not a boolean): PR_OPENED only, no READY_FOR_QA" % n
                if line not in self._other_lines:
                    self._other_lines.append(line)
            return out
        if act == "ready_for_review":
            if pr.get("draft") is True:      # row 2375: the read of the PR says it is a draft again: no signal
                return []
            when = pr.get("updated_at") or p.get("created_at")      # row 2375: the real Events API object has no updated_at; feed_events adds it with one pr.get, and the event time stands in when that read failed
            if not isinstance(when, str):
                line = "NOT CHECKED: PR %d marked ready without a readable time (no updated_at, no created_at): no READY_FOR_QA" % n
                if line not in self._other_lines:
                    self._other_lines.append(line)
                return []
            return [self._ev("pr:%d:ready:%s:%s" % (n, head, dubai(when)), "READY_FOR_QA", p["sender"]["login"], when, ticket=self.pr_row.get(n),
                             head=head, evidence=pr.get("html_url"), pr=n)]
        if act == "closed" and pr.get("merged") is not True and n not in self._merged:
            self.pr_row.pop(n, None)      # row 2042 ruling (a): a PR closed UNMERGED releases its ticket (a merged PR keeps it)
        if act != "closed" or pr.get("merged") is not True:
            self.dropped.append(("pull_request", act))      # labels, review decisions, mergeable_state: dropped by ruling
            return []
        self._merged.add(n)      # a merged PR keeps its ticket for good: a stray later closed event does not release it
        by, sha, sid = pr["merged_by"]["login"], need(pr["merge_commit_sha"], str), "pr:%d:merged:%s" % (n, pr["merge_commit_sha"])
        out = dict(head=head, result="pass", outside=by not in PIPELINE_ACTORS)
        if not rev:
            return [self._ev(sid, "MERGED", by, pr["merged_at"], ticket=self.pr_row.get(n) or own, evidence=sha, pr=n, **out)]
        m = _REVERTS.search(pr.get("body") or "") or _REVERT_BRANCH.match(branch or "")      # the revert names the PR it undoes; its row is that PR's row
        orig = int(m.group(1)) if m else None
        tk = self.pr_row.get(orig)      # only the row mapped to the reverted PR; the revert's own title, body and branch attribute nothing
        if tk is None:
            line = "NOT CHECKED: revert PR %d undoes PR %s, which maps to no ticket" % (n, orig)
            if line not in self._other_lines:
                self._other_lines.append(line)
        return [self._ev(sid, "PR_REVERTED", by, pr["merged_at"], ticket=tk, evidence=pr.get("html_url"),
                         revert_pr=n, reverted_pr=orig, **out)]

    def _claim(self, pr, branch, rev):
        user = pr.get("user")
        if rev or not isinstance(user, dict) or user.get("login") != ALLOWED_AUTHOR:
            return None
        m = _BRANCH_ROW.match(branch) if isinstance(branch, str) else None
        got = m.group(1) if m else link_of(self.plan_repo, pr.get("body"))
        if got is not None or pr.get("number") in self.pr_row:
            return got
        rows = set(_TITLE_ROW.findall(pr.get("title") if isinstance(pr.get("title"), str) else ""))      # row 2398: only when the branch and the plan link give nothing: exactly one distinct "Row N" in the title
        if len(rows) == 1:
            return rows.pop()
        line = "NOT CHECKED: no usable Row N in the title of PR %s (none, or two different rows) and no row-<digits> branch or plan link: no ticket, nothing guessed" % pr.get("number")
        if line not in self._other_lines:
            self._other_lines.append(line)
        return None

    @staticmethod
    def _label(p, pr):
        """The label this `labeled` event is about: the payload's own label, else the only label the PR has."""
        if isinstance(p.get("label"), dict):
            return p["label"].get("name")
        names = [x.get("name") for x in pr.get("labels") or []]
        return names[0] if len(names) == 1 else None

    def _check(self, p):
        c = p["check_run"]
        if c["status"] != "completed":
            return []
        run, head, prs = need(c["id"], int), need(c["head_sha"], str), c.get("pull_requests") or []
        if c.get("name") != REQUIRED_CHECK and not (p["sender"]["login"] == MERGIFY and "queue" in str(c.get("name")).lower() and c.get("conclusion") in _FAIL):
            self.dropped.append(("check_run", c.get("name")))      # row 2042: a CI_RESULT only from the required check; Mergify's red queue check is still a MERGE_FAILED; the rest is listed as dropped, never silent
            return []
        res = "pass" if c["conclusion"] in _PASS else "fail" if c["conclusion"] in _FAIL else "not checked"
        if res == "fail" and p["sender"]["login"] == MERGIFY and "queue" in c["name"].lower():      # Mergify's own queue check red: the merge failed (NOT CHECKED: the real check name)
            return [self._ev("mergefail:%d" % run, "MERGE_FAILED", MERGIFY, c["completed_at"], ticket=self.pr_row.get(pr["number"]), head=head, result="fail",
                             evidence=c.get("html_url"), pr=pr["number"], check=need(c["name"], str), run_id=run) for pr in prs] or [
                self._ev("mergefail:%d" % run, "MERGE_FAILED", MERGIFY, c["completed_at"], head=head, result="fail", evidence=c.get("html_url"), check=need(c["name"], str), run_id=run)]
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
            return [self._ev("push:%s:%s" % (ref, after), "HEAD_CHANGED", actor, when, ticket=(_BRANCH_ROW.match(ref[11:]) or [None, None])[1] if actor == ALLOWED_AUTHOR else None, head=after, evidence=after, outside=forced,
                             previous_head=p.get("before"), forced=forced)]
        return []

    def _release(self, p):
        r = p["release"]
        if p["action"] != "published" or r.get("draft"):
            return []
        who, tag = p["sender"]["login"], need(r["tag_name"], str)
        return [self._ev("release:%s:%s" % (tag, r["id"]), "RELEASE_PUBLISHED", who, r["published_at"], head=r.get("target_commitish"), result="pass", evidence=tag,
                         outside=who not in PIPELINE_ACTORS, hand_tag=who not in PIPELINE_ACTORS)]      # hand_tag: the bool the rule rows T37 / T41 match on

    def _release_check(self, p):
        """A release check result {tag, ticket, result 'pass'|'fail', sender, checked_at} (what check_tag found for one row) -> RELEASE_CHECK_PASSED / RELEASE_CHECK_FAILED. Any other result is dropped and counted."""
        tag, ticket, res = need(p["tag"], str), need(p["ticket"], str), p.get("result")
        name = {"pass": "RELEASE_CHECK_PASSED", "fail": "RELEASE_CHECK_FAILED"}.get(res)
        if name is None:
            self.dropped.append(("release_check", "not checked"))
            return []
        who = p["sender"]["login"]
        return [self._ev("release_check:%s:%s:%s" % (tag, ticket, res), name, who, p["checked_at"], ticket=ticket, result=res, evidence=tag, tag=tag, outside=who not in PIPELINE_ACTORS)]


def release_items(check, tag, actor, when):
    """The output of release.in_tag.check_tag -> the release_check items the Collector takes: released rows pass, not_in_tag rows fail, not_checked rows are 'not checked' (counted as dropped)."""
    def one(ticket, res):
        return {"event": "release_check", "delivery": "%s:%s" % (tag, ticket), "payload": {"tag": tag, "ticket": str(ticket), "result": res, "sender": {"login": actor}, "checked_at": when}}
    return ([one(t, "pass") for t in check.get("released", [])] + [one(r["ticket"], "fail") for r in check.get("not_in_tag", [])] + [one(r["ticket"], "not checked") for r in check.get("not_checked", [])])
