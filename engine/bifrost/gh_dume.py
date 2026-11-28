"""P7 D2: the `gh` of the QUEUE_AGAIN executor (queue_again.execute) on Dum-E, the one writer to GitHub. DumeGh(transport): transport(op, args) -> the Dum-E result dict
({"status", "detail", ...}); args = {"repo": "code", "target": "<number or comment id>", "payload": {...}} (the request of dume_queue.request). Ops: pr.get (READ), issue.comments.list
(READ), issue.comment.edit (WRITE, the CLI is `dume comment-edit`; Dum-E allows it for two named roles only). Every reply is checked field by field; a reply that is not the expected shape,
a status that is not done/noop, or a transport that raises gives DumeGhError (the executor turns it into not_checked). Nothing is retried; a write is sent once.
Real detail shapes (as reported from real Dum-E replies, not run live here): pr.get {"pr": {state open/closed, head_sha 40 hex, merged bool, mergeable bool|None, ...}, "store"};
issue.comments.list {"count": int, "ids": [int], "last": [{id int, user str, body str, ...}], ...}; `last` is only the newest few. If len(last) < count the list is partial: it is returned as
`last`, but when it holds no Mergify comment the adapter raises DumeGhError('comment list incomplete') so the executor says not_checked (retried), never the final no_box.
issue.comment.edit: status done or noop. Extra fields are dropped, not passed on.
The adapter edits only a body that is a Mergify comment (its payload block) with the requeue box ticked: it never widens what the executor checks."""
import re

from . import queue_again

REPOS = {"insyncalan/clark": "code"}
OK = ("done", "noop")


class DumeGhError(Exception):
    pass


def _int(v, what):
    if type(v) is not int or v < 1:
        raise DumeGhError("%s is not a positive whole number: %r" % (what, v))
    return v


class DumeGh:
    def __init__(self, transport, repos=None):
        self.transport, self.repos = transport, dict(REPOS if repos is None else repos)

    def _call(self, op, repo, target, payload):
        if not isinstance(repo, str) or repo not in self.repos:
            raise DumeGhError("repo %r is not one this adapter serves" % (repo,))
        try:
            r = self.transport(op, {"repo": self.repos[repo], "target": str(target), "payload": payload})
        except Exception as e:
            raise DumeGhError("%s: transport %s: %s" % (op, type(e).__name__, e)) from e
        if not isinstance(r, dict) or r.get("status") not in OK:
            raise DumeGhError("%s: Dum-E did not answer done: %s" % (op, str(r.get("status") if isinstance(r, dict) else r)[:80]))
        return r.get("detail")

    def pr(self, repo, number):
        d = self._call("pr.get", repo, _int(number, "PR number"), {})
        p = d.get("pr") if isinstance(d, dict) else None
        if not isinstance(p, dict):
            raise DumeGhError("pr.get: reply has no pr")
        sha, merged, mg = p.get("head_sha"), p.get("merged"), p.get("mergeable")
        if (p.get("state") not in ("open", "closed") or not isinstance(sha, str) or not queue_again.SHA40.fullmatch(sha)
                or type(merged) is not bool or (mg is not None and type(mg) is not bool)):
            raise DumeGhError("pr.get: pr is not {state open/closed, head_sha, merged, mergeable}")
        out = {"state": p["state"], "head": {"sha": sha}, "merged": merged, "mergeable": mg}
        if "mergeable_state" in p:      # passed through as the reply gives it; absent when the reply has none
            out["mergeable_state"] = p["mergeable_state"]
        return out

    def comments_of(self, repo, number):
        d = self._call("issue.comments.list", repo, _int(number, "PR number"), {})
        last = d.get("last") if isinstance(d, dict) else None
        count, ids = d.get("count") if isinstance(d, dict) else None, d.get("ids") if isinstance(d, dict) else None
        if (type(count) is not int or count < 0 or not isinstance(last, list) or not isinstance(ids, list)
                or any(type(i) is not int for i in ids) or len(last) > count):
            raise DumeGhError("issue.comments.list: reply is not {count, ids, last}")
        out, seen = [], set()
        for c in last:
            if (not isinstance(c, dict) or type(c.get("id")) is not int or c["id"] < 1 or not isinstance(c.get("user"), str)
                    or not isinstance(c.get("body"), str)):
                raise DumeGhError("issue.comments.list: a comment is not {id, user, body}")
            if c["id"] in seen:
                raise DumeGhError("issue.comments.list: comment id %s twice" % c["id"])
            seen.add(c["id"])
            out.append({"id": c["id"], "user": {"login": c["user"]}, "body": c["body"]})
        if len(out) < count and not any(c["user"]["login"] == queue_again.BOT and "-*- Mergify Payload -*-" in c["body"] for c in out):
            raise DumeGhError("comment list incomplete: %d of %d comments, no Mergify comment among them" % (len(out), count))
        return out

    def edit_comment(self, repo, comment_id, body):
        _int(comment_id, "comment id")
        if not isinstance(body, str) or "-*- Mergify Payload -*-" not in body or not queue_again.TICKED.search(body) or queue_again.BOX.search(body):
            raise DumeGhError("not a Mergify comment with the requeue box ticked: not edited")
        self._call("issue.comment.edit", repo, comment_id, {"body": body})
        return {"id": comment_id}

    def label_add_request(self, repo, number, key, requester="engine", reason=""):
        """P7-02: the Dum-E request that adds the label `queue` to a PR (op issue.label.add, target the PR number, payload {"labels": ["queue"]}: the shape of op_label in tower/dume_consumer.py).
        Built and returned, never sent: this method makes no call. The sender (dume_queue.request) adds the time."""
        if not isinstance(repo, str) or repo not in self.repos:
            raise DumeGhError("repo %r is not one this adapter serves" % (repo,))
        if not isinstance(key, str) or not key.strip():
            raise DumeGhError("no request key")
        return {"v": 1, "key": key, "op": "issue.label.add", "repo": self.repos[repo], "target": str(_int(number, "PR number")), "payload": {"labels": ["queue"]},
                "requester": requester, "reason": reason}

    def field_request(self, repo, item, field, value, requester="ledger_sync", project=3):
        """P10 D7: the Dum-E request of op project.field.set (target "0", payload {project, item_id, field, value}: the shape of op_field_set in tower/dume_consumer.py, names not ids).
        Built, never sent. Dum-E allows requester ledger_sync for this op."""
        if not isinstance(repo, str) or repo not in self.repos:
            raise DumeGhError("repo %r is not one this adapter serves" % (repo,))
        if not all(isinstance(x, str) and x.strip() for x in (item, field, value)):
            raise DumeGhError("project.field.set needs item, field and value as text")
        return {"v": 1, "op": "project.field.set", "repo": self.repos[repo], "target": "0", "payload": {"project": project, "item_id": item, "field": field, "value": value}, "requester": requester}

    def field_set(self, repo, item, field, value):
        """Sends project.field.set once (requester ledger_sync) and returns the reply time (whole seconds, the reply's `ts`). A reply without a time is an error: nothing is recorded on a guess."""
        req = self.field_request(repo, item, field, value)
        try:
            r = self.transport(req["op"], {"repo": req["repo"], "target": req["target"], "payload": req["payload"], "requester": req["requester"]})
        except Exception as e:
            raise DumeGhError("project.field.set: transport %s: %s" % (type(e).__name__, e)) from e
        if not isinstance(r, dict) or r.get("status") not in OK:
            raise DumeGhError("project.field.set: Dum-E did not answer done: %s" % (str(r.get("detail") or r.get("status") if isinstance(r, dict) else r)[:80]))
        ts = r.get("ts")
        if type(ts) is not int or ts < 1:
            raise DumeGhError("project.field.set: reply has no whole-second time")
        return ts
