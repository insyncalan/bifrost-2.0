"""P9a Dum-E collector core: GitHub facts -> engine events, handed to a sink. Standard library only, no network, no credential.
The only output is `emit(event_dict)` (the P1 store / Dum-E gateway plugs in there later). The collector decides nothing about a stage: it names the fact.
Input is webhook-shaped items {"event": <github event name>, "delivery": <id>, "payload": {...}}; the hourly catch-up reader and the ETag poller
hand over the same shape (a transport adapts REST reads to it), so a fact seen live and again in the catch-up is ONE event.
Event id = source + source id ("github:" + an id taken from the fact itself, never the delivery id), so seeing a fact twice changes nothing.
Every event: event_id, source, source_id, name, ticket, head_sha, actor, time (Dubai, +04:00), result (pass/fail/not checked), evidence, outside_pipeline.
Check results also carry run_id, finished_at, check and `stale` (an older run on the same head than one already seen; the newest per head wins, so a late
older result is recorded for the audit but is flagged stale and never replaces the newer one in current_checks()).
LIMIT: row links come from the branch `row-<id>`, the title `Row <id>` or the PRs the collector has seen; a PR it cannot link gets ticket None (recorded, never dropped).
Board facts are not collected here. Issues (a new plan issue = TICKET_CREATED, an edit = ISSUE_EDITED) and a published release (RELEASE_PUBLISHED) are (P9b, Keeper duties 5 and 9); only issues of `plan_repo` count. State is in memory (state()/load_state() for the store to persist)."""
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

SOURCE = "github"
PIPELINE_ACTORS = ("mergify[bot]", "github-actions[bot]")   # acts by these are the pipeline's own; any other login is a hand act (OUTSIDE_PIPELINE)
DUBAI = timezone(timedelta(hours=4))
_ROW = re.compile(r"(?:^|[^A-Za-z0-9])row[-\s:#]*(\d+)", re.I)
_REVERTS = re.compile(r"reverts?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", re.I)
_REVERT_BRANCH = re.compile(r"^revert-(\d+)")
_MERGIFY_PAYLOAD = re.compile(r"-\*- Mergify Payload -\*-\s*(\{.*?\})\s*-\*- Mergify Payload End -\*-", re.S)      # the JSON Mergify hides in its bot comment
MERGIFY_BOT = "mergify[bot]"
_DRAFT_TITLE = re.compile(r"^merge queue: \w+ #(\d+)")      # Mergify's draft PR "merge queue: checking #2507 on main (3a41155)" names the PR it tests


class NotChecked(Exception):
    """a read that failed: the answer is 'not checked'."""


QUEUE_LABEL = "queue"       # the label Dum-E adds when the engine orders a PR into Mergify's queue (merge_path.queue_order)


def dubai(ts):
    """GitHub stamp (2026-11-26T20:00:00Z, +00:00 or any other offset, optional fraction) -> Dubai time, e.g. 2026-11-27T00:00:00+04:00 (RULES 15)."""
    if not ts:
        return None
    t = datetime.fromisoformat(re.sub(r"\.\d+", "", ts.strip().replace("Z", "+00:00")))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.astimezone(DUBAI).isoformat()


def dubai_epoch(sec):
    return datetime.fromtimestamp(sec, timezone.utc).astimezone(DUBAI).isoformat() if sec else None


def _row_from(*texts):
    for t in texts:
        m = _ROW.search(t or "")
        if m:
            return m.group(1)
    return None


def _result(conclusion):
    if conclusion == "success":
        return "pass"
    if conclusion in ("failure", "timed_out", "action_required", "startup_failure"):
        return "fail"
    return "not checked"


class Collector:
    def __init__(self, emit, plan_repo="insyncalan/clark-plan", merge_facts=False):
        self.merge_facts = merge_facts      # True: a merge also gives a MERGE_FACTS line (what the read said: tree, files, queue, merger); off until its reader is wired
        self.emit, self.plan_repo = emit, plan_repo
        self.seen = set()          # event ids already handed on
        self.pr_row = {}           # PR number -> ticket
        self.branch_row = {}       # branch -> ticket
        self.drafts = {}           # (PR, head) -> times converted back to draft
        self.checks = {}           # head sha -> check name -> newest result (dict)
        self.draft_of = {}         # draft PR number (Mergify merge queue) -> the PR number it tests
        self.pr_files = {}         # PR number -> the PR's file list, when a read gave it (pull_request.pr_files); the MERGE_FAILED body carries it
        self.fixes = set()         # (ticket, fixed head) already recorded as REWORK_FIX_RECORDED
        self.pr_head = {}          # PR number -> the newest head sha seen for it (a Mergify comment does not name the head)
        self.is_read = False       # the item being ingested is a REST read (delivery "rest:<n>")
        self.is_hourly = False     # ... and it is the hourly open-PR read: today the one caller of rest_pr_item(hourly=True) is the dirty branch of live_reads.mergeable_items (queued PRs only), so the head fact fires for dirty queued PRs only; dume_pr_item (P7-12 conflict reads) never sets it

    # ---- state for the store to keep ----
    def state(self):
        return {"seen": sorted(self.seen), "pr_row": dict(self.pr_row), "branch_row": dict(self.branch_row), "checks": self.checks, "drafts": [[n, h, c] for (n, h), c in sorted(self.drafts.items())], "pr_head": dict(self.pr_head), "draft_of": dict(self.draft_of), "pr_files": dict(self.pr_files), "fixes": sorted(self.fixes)}

    def load_state(self, s):
        self.seen, self.pr_row, self.branch_row, self.checks = set(s["seen"]), dict(s["pr_row"]), dict(s["branch_row"]), s["checks"]
        self.drafts = {(n, h): c for n, h, c in s.get("drafts", [])}
        self.pr_head = {int(k): v for k, v in s.get("pr_head", {}).items()}      # a saved json has text keys
        self.draft_of = {int(k): v for k, v in s.get("draft_of", {}).items()}
        self.pr_files = {int(k): v for k, v in s.get("pr_files", {}).items()}
        self.fixes = {tuple(x) for x in s.get("fixes", [])}

    def current_checks(self, head):
        return dict(self.checks.get(head, {}))

    # ---- input ----
    def ingest(self, item):
        self.is_read = str(item.get("delivery") or "").startswith("rest:")      # a REST read (rest_pr_item), not a live event
        self.is_hourly = self.is_read and item.get("hourly") is True
        h = {"pull_request": self._pr, "check_run": self._check, "push": self._push, "issues": self._issue, "release": self._release, "issue_comment": self._comment, "rework_fix": self._rework_fix}.get(item.get("event"))
        if h:
            h(item.get("payload") or {})

    def catch_up(self, reader, since=None):
        """hourly catch-up: reader(since) returns webhook-shaped items; the same ingest, so repeats are dropped by id."""
        for item in reader(since):
            self.ingest(item)

    def _put(self, source_id, name, **f):
        eid = SOURCE + ":" + source_id
        if eid in self.seen:
            return None
        self.seen.add(eid)
        e = dict(event_id=eid, source=SOURCE, source_id=source_id, name=name, ticket=None, head_sha=None, actor=None, time=None,
                 result="not checked", evidence=None, outside_pipeline=False)
        e.update(f)
        self.emit(e)
        return e

    def _row(self, pr_number=None, branch=None, *texts):
        t = self.pr_row.get(pr_number) or self.branch_row.get(branch) or _row_from(branch, *texts)
        return t

    def _files_of(self, n):
        """The PR's files for a line that can become a MERGE_FAILED: pr_files (None = not read) and, when not read, files_request: the recorded request for the read to add (pulls/N/files, given
        back as pull_request.pr_files). A request on the line, never a live call."""
        f = self.pr_files.get(n)
        return {"pr_files": f} if f is not None else {"pr_files": None, "files_request": "pulls/%s/files" % n}

    # ---- pull requests: ready, merge, revert ----
    def _pr(self, p):
        pr, act = p.get("pull_request") or {}, p.get("action")
        n, head = pr.get("number"), (pr.get("head") or {}).get("sha")
        branch, title = (pr.get("head") or {}).get("ref"), pr.get("title")
        rev = _REVERT_BRANCH.match(branch or "") or (title or "").startswith("Revert ")
        own = _row_from(branch, title) if not rev else None
        if own:
            self.pr_row[n] = own
            self.branch_row[branch] = own
        draft = _DRAFT_TITLE.match(title or "") if (branch or "").startswith("mergify/merge-queue/") else None
        seen_head = self.pr_head.get(n)      # the head before this event moves it (the fallback for previous_head)
        if draft and n:
            self.draft_of[n] = int(draft.group(1))      # a draft is not a ticket PR: its head says nothing about the PR it tests
        elif n and head:
            self.pr_head[n] = head
        sender = (p.get("sender") or {}).get("login")
        files = shaped(None, pr.get("pr_files"), None, None)["files"]
        if n and files is not None:
            self.pr_files[n] = files      # a read that gave the PR's files; a later read without them leaves them as they were
        if (pr.get("state") == "open" and pr.get("mergeable_state") == "dirty" and not pr.get("merged")
                and any(l.get("name") == QUEUE_LABEL for l in pr.get("labels") or [])):
            # a queued PR that no longer merges cleanly: one fact per PR + head (a later read of the same head adds nothing)
            self._put("pr:%s:conflict:%s" % (n, head), "MERGE_CONFLICT", ticket=self._row(n, branch, title), head_sha=head, actor=sender,
                      time=dubai(pr.get("updated_at")), result="fail", evidence=pr.get("html_url"), pr=n, **self._files_of(n))
        if act == "synchronize" and not draft and type(n) is int and n > 0 and _fact(head, "sha"):
            # P9a-12: the PR's head moved. One fact per (PR, new head), so the live event and the catch-up read are one event. No row, no fact. previous_head: the payload's
            # `before`, else the head seen before this event (never the new head itself), else None. forced: only when the payload says so (a synchronize has no such field: false).
            ticket = self._row(n, branch, title)
            before = _fact(p.get("before"), "sha") or (seen_head if seen_head != head else None)
            if ticket:
                self._put("pr:%s:head:%s" % (n, head), "PR_HEAD_CHANGED", ticket=ticket, head_sha=head, actor=sender, time=dubai(pr.get("updated_at")), evidence=pr.get("html_url"),
                          pr=n, previous_head=_fact(before, "sha"), forced=p.get("forced") is True)
        if act is None and self.is_hourly and pr.get("state") == "open" and not pr.get("merged") and not draft and type(n) is int and n > 0 and _fact(head, "sha") and _fact(seen_head, "sha") and seen_head != head:
            # P9a-13: the hourly read of an open PR shows a head other than the last one seen: the same fact and key as a synchronize (so one event for both). No earlier head: no fact (one head is not a change).
            ticket = self._row(n, branch, title)
            if ticket:
                self._put("pr:%s:head:%s" % (n, head), "PR_HEAD_CHANGED", ticket=ticket, head_sha=head, actor=sender, time=dubai(pr.get("updated_at")), evidence=pr.get("html_url"),
                          pr=n, previous_head=seen_head, forced=False)
        if act == "ready_for_review":
            # key on the fact: PR + head + the ready time when named (timeline event), else PR + head + how many times it went back to draft (never updated_at,
            # which a later read of the same PR moves)
            at = pr.get("ready_for_review_at")
            k = dubai(at) if at else "draft%d" % self.drafts.get((n, head), 0)
            self._put("pr:%s:ready_for_review:%s:%s" % (n, head, k), "READY_FOR_QA", ticket=self._row(n, branch, title),
                      head_sha=head, actor=sender, time=dubai(at or pr.get("updated_at")), evidence=pr.get("html_url"), pr=n)
        elif act == "converted_to_draft":
            self.drafts[(n, head)] = self.drafts.get((n, head), 0) + 1
        elif act == "closed" and pr.get("merged"):
            by = (pr.get("merged_by") if isinstance(pr.get("merged_by"), dict) else {}).get("login") or sender
            if rev:
                self._revert(pr, n, by)
            else:
                facts = dict(merge_facts(pr), repo=_fact((p.get("repository") or {}).get("full_name") if isinstance(p.get("repository"), dict) else None, str)
                             or _fact((((pr.get("base") or {}).get("repo") or {}) if isinstance(pr.get("base"), dict) else {}).get("full_name"), str))
                who = dict(ticket=self._row(n, branch, title), head_sha=head, actor=by, time=dubai(pr.get("merged_at") or pr.get("updated_at")), pr=n)
                self._put("pr:%s:merged:%s" % (n, pr.get("merge_commit_sha")), "MERGED", result="pass", evidence=pr.get("merge_commit_sha"),
                          outside_pipeline=by not in PIPELINE_ACTORS, **who, **facts)
                if self.merge_facts and any(facts[k] is not None for k in READ_LATER):
                    # what a read said about the merge is its own fact: a later read that knows more (the files, the tree, the queue's run) is a new
                    # line, never the same merge with other content; the id names what was read
                    said = hashlib.sha256(json.dumps({k: facts[k] for k in READ_LATER}, sort_keys=True).encode("utf-8", "replace")).hexdigest()[:16]
                    self._put("pr:%s:merge-facts:%s:%s" % (n, pr.get("merge_commit_sha"), said), "MERGE_FACTS", result="pass", evidence=pr.get("merge_commit_sha"), **who, **facts)

    def _revert(self, pr, n, by):
        """a merged revert PR: link it to the row of the PR it reverts (seen PR, else the revert's own branch/title/body)."""
        branch, title, body = (pr.get("head") or {}).get("ref"), pr.get("title"), pr.get("body")
        m = _REVERTS.search(body or "") or _REVERT_BRANCH.match(branch or "")
        orig = int(m.group(1)) if m else None
        ticket = self.pr_row.get(orig) or _row_from(branch, title, body)
        self._put("pr:%s:merged:%s" % (n, pr.get("merge_commit_sha")), "PR_REVERTED", ticket=ticket, head_sha=(pr.get("head") or {}).get("sha"), actor=by,
                  time=dubai(pr.get("merged_at") or pr.get("updated_at")), result="pass", evidence=pr.get("html_url"),
                  outside_pipeline=by not in PIPELINE_ACTORS, revert_pr=n, reverted_pr=orig)

    # ---- check runs: CI and Mergify ----
    def _check(self, p):
        c = p.get("check_run") or {}
        if c.get("status") != "completed":
            return
        head, name, run = c.get("head_sha"), c.get("name"), c.get("id")
        prs = c.get("pull_requests") or []
        n = prs[0].get("number") if prs else None
        branch = (c.get("check_suite") or {}).get("head_branch")
        if n and head:
            self.pr_head.setdefault(n, head)      # only fills a gap: a pull_request event names the head, a late check on an older head must not move it back
        # "Tests passed" on a merge-queue draft is run by GitHub Actions (real raw read, clark#2510/#2518, 27-11), not by Mergify's app: the draft's branch says it is the queue's run
        mergify = (c.get("app") or {}).get("slug") == "mergify" or (name == "Tests passed" and branch is not None and branch.startswith("mergify/merge-queue/"))
        fin = c.get("completed_at")
        cur = self.checks.setdefault(head, {}).get(name)
        stale = bool(cur) and (cur["finished_utc"], cur["run_id"]) > (fin, run)
        res = _result(c.get("conclusion"))
        e = self._put("check_run:%s" % run, "MERGIFY_RESULT" if mergify else "CI_RESULT", ticket=self._row(n, branch), head_sha=head,
                      actor=(p.get("sender") or {}).get("login"), time=dubai(fin), result=res, evidence=c.get("html_url"),
                      run_id=run, check=name, finished_at=dubai(fin), finished_utc=fin, stale=stale, pr=n, queue_pr=self.draft_of.get(n),
                      **(self._files_of(n) if n and res == "fail" else {}))      # a red run can become MERGE_FAILED: it carries the PR's files like the conflict and dequeue lines
        if e and not stale and e["result"] != "not checked":   # a cancelled or skipped run (superseded, rule 21) never replaces an earlier result
            self.checks[head][name] = dict(run_id=run, result=e["result"], finished_at=e["finished_at"], finished_utc=fin)

    # ---- Mergify's bot comment: the queue says it let a PR go ----
    def _comment(self, p):
        """Mergify's bot comment on a PR carries a JSON payload; state "dequeued" = the PR left the queue without merging (clark#2507, 27-11: a red run on the draft
        reaches us only this way, 'Tests passed' never reports a fail there). One fact per queue entry (PR + queued_at + left_at), so the comment edited again is the
        same event. Only mergify[bot], only on a pull request. The collector names the fact and its code; merge_path decides what it means."""
        i, c = p.get("issue") or {}, p.get("comment") or {}
        n = i.get("number")
        if not n or not i.get("pull_request") or (c.get("user") or {}).get("login") != MERGIFY_BOT or p.get("action") not in ("created", "edited"):
            return
        for raw in _MERGIFY_PAYLOAD.findall(c.get("body") or ""):
            try:
                pay = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(pay, dict) or pay.get("state") != "dequeued" or not pay.get("left_at"):
                continue
            why = pay.get("dequeue_reason") if isinstance(pay.get("dequeue_reason"), dict) else {}
            self._put("pr:%s:dequeued:%s:%s" % (n, pay.get("queued_at"), pay["left_at"]), "MERGE_DEQUEUED", ticket=self._row(n, None, i.get("title")), head_sha=self.pr_head.get(n),
                      actor=MERGIFY_BOT, time=dubai(pay["left_at"]), evidence=c.get("html_url"), pr=n, queued_at=pay.get("queued_at"), left_at=pay["left_at"],
                      dequeue_code=why.get("code"), dequeue_checks=why.get("checks"), **self._files_of(n))

    # ---- a recorded fix in Rework (P7-06): the facts the ledger's REWORK_FIX_RECORDED event is made of ----
    def _rework_fix(self, p):
        """payload: ticket, pr, fixed_head, fix_files, proofs, read_head, recorded_at. One fact per (ticket, fixed head): a repeat is dropped. A record without a whole read_head is not emitted and takes no key (P7-06b ruling 27-11), so a later whole record of the same fix is kept; github_lines.envelope refuses a line that is not whole too.
        Whether the ticket is in Rework is not known here: the rework submit step needs the ticket's MERGE_FAILED and records NOT CHECKED without one."""
        t, head, read = p.get("ticket"), _fact(p.get("fixed_head"), "sha"), _fact(p.get("read_head"), "sha")
        if type(t) not in (str, int) or not str(t).strip() or not head or not read or (str(t).strip(), head) in self.fixes:
            return
        self.fixes.add((str(t).strip(), head))
        self._put("rework-fix:%s:%s" % (str(t).strip(), head), "REWORK_FIX_RECORDED", ticket=str(t).strip(), head_sha=head, actor=p.get("actor") or "dume-bot", time=dubai(p.get("recorded_at")) if p.get("recorded_at") else None,
                  result="pass", pr=p.get("pr"), fixed_head=head, fix_files=p.get("fix_files"), proofs=p.get("proofs"), read_head=read)

    # ---- plan issues (Keeper duty 5) and releases (duty 9) ----
    def _issue(self, p):
        """a new issue of the plan repo is a ticket (stage 0 row); an edit refreshes the body copy. Keyed on the fact (issue number; for an edit its updated_at), so a live
        event and the catch-up read are one event. Pull requests that GitHub also lists as issues, and other repositories, are not tickets."""
        i, act = p.get("issue") or {}, p.get("action")
        if (p.get("repository") or {}).get("full_name") != self.plan_repo or i.get("pull_request") or not i.get("number"):
            return
        n, who = i["number"], (p.get("sender") or {}).get("login")
        copy = dict(ticket=str(n), actor=who, evidence=i.get("html_url"), title=i.get("title"), body=i.get("body"), labels=[l.get("name") for l in i.get("labels") or []])
        if act == "opened":
            self._put("issue:%s:opened" % n, "TICKET_CREATED", time=dubai(i.get("created_at")), result="pass", **copy)
        elif act == "edited":
            self._put("issue:%s:edited:%s" % (n, i.get("updated_at")), "ISSUE_EDITED", time=dubai(i.get("updated_at")), result="pass", **copy)

    def _release(self, p):
        r = p.get("release") or {}
        if p.get("action") != "published" or r.get("draft") or not r.get("tag_name"):
            return
        who = (p.get("sender") or {}).get("login")
        self._put("release:%s:%s" % (r["tag_name"], r.get("id")), "RELEASE_PUBLISHED", head_sha=r.get("target_commitish"), actor=who, time=dubai(r.get("published_at")), result="pass",
                  evidence=r["tag_name"], assets=[a.get("name") for a in r.get("assets") or []], prerelease=bool(r.get("prerelease")), outside_pipeline=who not in PIPELINE_ACTORS)

    # ---- pushes: HEAD_CHANGED, tags ----
    def _push(self, p):
        ref, after, before = p.get("ref") or "", p.get("after"), p.get("before")
        actor = (p.get("sender") or {}).get("login") or (p.get("pusher") or {}).get("name")
        when = dubai_epoch((p.get("repository") or {}).get("pushed_at"))
        if ref.startswith("refs/tags/") and not p.get("deleted"):
            tag = ref[len("refs/tags/"):]
            self._put("tag:%s:%s" % (tag, after), "TAG_CREATED", head_sha=after, actor=actor, time=when, evidence=tag, outside_pipeline=actor not in PIPELINE_ACTORS)
        elif ref.startswith("refs/heads/") and ref != "refs/heads/main" and not p.get("deleted"):
            branch, forced = ref[len("refs/heads/"):], bool(p.get("forced"))
            self._put("push:%s:%s" % (ref, after), "HEAD_CHANGED", ticket=self.branch_row.get(branch) or _row_from(branch), head_sha=after, actor=actor, time=when,
                      evidence=after, previous_head=before, forced=forced, outside_pipeline=forced, branch=branch)


_SHA40 = re.compile(r"[0-9a-f]{40}")
READ_LATER = ("tree", "files", "queue", "merged_by")      # the facts of a merge a later read can add; the rest (PR, merge sha, repo) every read gives
MAX_FILES = 3000              # a longer list is not taken as whole: files is None (not read)
QUEUE_FACTS = {"pr": int, "head_sha": "sha", "head_ref": str, "tree": "sha", "conclusion": str, "run_url": str, "run_id": int}


def _fact(v, kind):
    """A value of the shape asked for, else None: a fact of another shape was not read."""
    if kind == "sha":
        return v if isinstance(v, str) and _SHA40.fullmatch(v) else None
    return v if type(v) is kind and (v > 0 if kind is int else bool(v.strip())) else None


def merge_facts(pr):
    """What the read said about a merge, for the MERGED line (the release cut reads it back from the ledger): merge_sha and merged_by are GitHub's own PR
    fields; tree (of the merge commit), files (EVERY path the merge changed) and queue (the merge queue's draft PR: pr, head_sha, head_ref, tree, and the
    conclusion, run_url and run_id of its combined run) are not in a PR payload: the transport reads them and gives them as pull_request.merge_facts.
    A fact that is not there or has another shape is None: None is 'not read', [] is 'no file changed'. The line also names `repo` (the payload's
    repository, or the PR's base repo). With Collector(merge_facts=True), when a read gave one of tree, files, queue or merged_by, a second line MERGE_FACTS says so: its id names what was
    read, so a later read that knows more is a new line."""
    more = pr.get("merge_facts") if isinstance(pr.get("merge_facts"), dict) else {}
    by = pr.get("merged_by") if isinstance(pr.get("merged_by"), dict) else {}
    return dict(shaped(more.get("tree"), more.get("files"), more.get("queue"), by.get("login")), merge_sha=_fact(pr.get("merge_commit_sha"), "sha"))


def shaped(tree, files, queue, merged_by):
    """The four facts a later read can add, each in its shape or None. files: a list of paths as written (no blank, none over 1000 characters, at most
    MAX_FILES of them: a longer list is not known to be whole)."""
    whole = isinstance(files, list) and len(files) <= MAX_FILES and all(isinstance(x, str) and x.strip() and len(x) <= 1000 for x in files)
    queue = {k: _fact(queue.get(k), kind) for k, kind in QUEUE_FACTS.items()} if isinstance(queue, dict) else None
    return {"tree": _fact(tree, "sha"), "files": list(files) if whole else None, "queue": queue if queue and any(v is not None for v in queue.values()) else None,
            "merged_by": _fact(merged_by, str)}


def rest_pr_item(pr, hourly=False):
    """catch-up adapter: a REST PR read -> webhook-shaped item. hourly=True marks the hourly open-PR read (item["hourly"] = True; only live_reads.mergeable_items sets it): only that read can give PR_HEAD_CHANGED (P9a-13), a conflict read (P7-12) never. A read says what the PR IS, not what just happened, so no action is invented:
    a merged PR is `closed` (the merge fact is real: merged_at, merge sha); anything else gets action None and yields no event. Input is not modified."""
    item = {"event": "pull_request", "delivery": "rest:%s" % pr.get("number"),
            "payload": {"action": "closed" if pr.get("merged") or pr.get("merged_at") else None, "number": pr.get("number"),
                        "pull_request": dict(pr, merged=bool(pr.get("merged") or pr.get("merged_at"))), "sender": pr.get("merged_by") or pr.get("user")}}
    if hourly:
        item["hourly"] = True
    return item


def dume_pr_item(d):
    """The Dum-E pr.get detail (flat: head_sha, head_ref, labels as names, mergeable bool|None, mergeable_state) -> a webhook-shaped PR item (rest_pr_item). The state is "dirty" only
    for a read that says so itself: mergeable False (GitHub: conflicts) with mergeable_state "dirty" or not given. mergeable None (GitHub still computing), a contradicting pair or a
    detail that is not this shape is "unknown": no conflict fact (nothing guessed). A read that says mergeable True with mergeable_state "clean" is "clean" (not a wait). Input is not modified."""
    d = d if isinstance(d, dict) else {}
    sha, labels = d.get("head_sha"), d.get("labels")
    ok = isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) and isinstance(labels, list) and all(isinstance(x, str) for x in labels)
    dirty = ok and d.get("mergeable") is False and d.get("mergeable_state") in ("dirty", None)
    clean = ok and d.get("mergeable") is True and d.get("mergeable_state") == "clean"
    return rest_pr_item({"number": d.get("number"), "title": d.get("title"), "state": d.get("state"), "merged": d.get("merged") is True, "merged_at": d.get("merged_at"),
                         "mergeable_state": "dirty" if dirty else "clean" if clean else "unknown", "updated_at": d.get("updated_at"), "html_url": d.get("html_url"),
                         "head": {"sha": sha if ok else None, "ref": d.get("head_ref")}, "labels": [{"name": x} for x in labels] if ok else []})


def rest_issue_item(issue, repo):
    """catch-up adapter: a REST issue read -> a webhook-shaped `opened` item of `repo` (an issue that exists was opened; the id is the number, so a live event and this read are one event)."""
    return {"event": "issues", "delivery": "rest:issue:%s" % issue.get("number"),
            "payload": {"action": "opened", "issue": issue, "repository": {"full_name": repo}, "sender": issue.get("user")}}


class EtagPoller:
    """ETag polling (the idea of the tower dume_keeper_poll.py / keeper.api): transport(path, headers) -> (status, etag, body) is injected, so this module
    holds no credential and makes no call. 304 -> None (nothing new); 200 -> body, etag kept; any error -> NotChecked (an unread answer is never reported as nothing new)."""
    def __init__(self, transport, etags=None):
        self.transport, self.etags = transport, dict(etags or {})

    def get(self, path):
        headers = {"If-None-Match": self.etags[path]} if path in self.etags else {}
        try:
            status, etag, body = self.transport(path, headers)
        except Exception as e:
            raise NotChecked("%s: %s" % (path, type(e).__name__))
        if status == 304:
            return None
        if status != 200:
            raise NotChecked("%s: status %s" % (path, status))
        if etag:
            self.etags[path] = etag
        return body

    def state(self):
        return dict(self.etags)
