"""P7 D2: the `gh` of the QUEUE_AGAIN executor (queue_again.execute) on Dum-E, the one writer to GitHub. DumeGh(transport): transport(op, args) -> the Dum-E result dict
({"status", "detail", ...}); args = {"repo": "code", "target": "<number or comment id>", "payload": {...}} (the request of dume_queue.request). Ops: pr.get (READ), issue.comments.list
(READ), issue.comment.edit (WRITE, the CLI is `dume comment-edit`; Dum-E allows it for jarvis and wanda only). Every reply is checked field by field; a reply that is not the expected shape,
a status that is not done/noop, or a transport that raises gives DumeGhError (the executor turns it into not_checked). Nothing is retried; a write is sent once.
Expected detail: pr.get {"state": str, "head": {"sha": 40 hex}}; issue.comments.list {"comments": [{"id": int>0, "user": {"login": str}, "body": str}], "complete": True};
issue.comment.edit: status done or noop. Extra fields are dropped, not passed on. (These detail shapes are NOT CHECKED against a live Dum-E.)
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
        head = d.get("head") if isinstance(d, dict) else None
        sha = head.get("sha") if isinstance(head, dict) else None
        if not isinstance(d.get("state") if isinstance(d, dict) else None, str) or not d["state"] or not isinstance(sha, str) or not queue_again.SHA40.fullmatch(sha):
            raise DumeGhError("pr.get: reply is not {state, head.sha}")
        return {"state": d["state"], "head": {"sha": sha}}

    def comments_of(self, repo, number):
        d = self._call("issue.comments.list", repo, _int(number, "PR number"), {})
        if not isinstance(d, dict) or d.get("complete") is not True or not isinstance(d.get("comments"), list):
            raise DumeGhError("issue.comments.list: reply is not a complete list")
        out, seen = [], set()
        for c in d["comments"]:
            user = c.get("user") if isinstance(c, dict) else None
            if (not isinstance(c, dict) or type(c.get("id")) is not int or c["id"] < 1 or not isinstance(user, dict)
                    or not isinstance(user.get("login"), str) or not isinstance(c.get("body"), str)):
                raise DumeGhError("issue.comments.list: a comment is not {id, user.login, body}")
            if c["id"] in seen:
                raise DumeGhError("issue.comments.list: comment id %s twice" % c["id"])
            seen.add(c["id"])
            out.append({"id": c["id"], "user": {"login": user["login"]}, "body": c["body"]})
        return out

    def edit_comment(self, repo, comment_id, body):
        _int(comment_id, "comment id")
        if not isinstance(body, str) or "-*- Mergify Payload -*-" not in body or not queue_again.TICKED.search(body) or queue_again.BOX.search(body):
            raise DumeGhError("not a Mergify comment with the requeue box ticked: not edited")
        self._call("issue.comment.edit", repo, comment_id, {"body": body})
        return {"id": comment_id}
