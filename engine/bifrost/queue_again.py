"""P7 D2, the executor of the QUEUE_AGAIN order (merge_path.requeue_order): put an interrupted PR back in Mergify's merge queue as it is, the way it was done by hand on clark#2507
(27-11 12:37): in Mergify's own comment of the dequeued PR, tick the box `- [ ] Requeue this pull request <!-- mergify:queue-control:requeue -->` ('[ ]' -> '[x]', that one line,
PATCH issues/comments/<id> with the full body). Mergify then answers 'Requeue requested' and queues the PR again.

    execute(order, gh, repo, done=None) -> {"ok", "status", "reason", "comment_id"}

`gh` is the caller's GitHub client (Dum-E's, the one writer to GitHub; here a fake in the tests): pr(repo, n) -> {"state", "head": {"sha"}}, comments_of(repo, n) -> [{"id", "user": {"login"}, "body"}],
edit_comment(repo, comment_id, body). This module makes no call of its own and is not wired to anything live. `done` is the set of order keys already executed (one order, one tick).
Statuses: ticked | requeue_requested (ok: the box was ticked; the second once Mergify's answer is read back) | already_done (ok) | bad_order | not_open | head_changed | not_checked |
no_box | not_dequeued | edit_not_seen (not ok). Nothing is ticked unless: the order is well formed, the PR is open at the ordered head, the comment is Mergify's, its payload says
'dequeued' and it holds the box. LIMIT: the wording of Mergify's box is Mergify's and may change: then 'no_box' and nothing is guessed."""
import json
import re

BOT = "mergify[bot]"
KEY = "mergify:queue-control:requeue"
BOX = re.compile(r"^(- \[) (\] Requeue this pull request <!-- " + re.escape(KEY) + r" -->[ \t]*\r?)$", re.M)
TICKED = re.compile(r"^- \[x\] Requeue this pull request <!-- " + re.escape(KEY) + r" -->", re.M)
PAYLOAD = re.compile(r"-\*- Mergify Payload -\*-\s*(\{.*?\})\s*-\*- Mergify Payload End -\*-", re.S)
SHA40 = re.compile(r"[0-9a-f]{40}")


def _res(ok, status, reason="", comment_id=None):
    return {"ok": ok, "status": status, "reason": reason, "comment_id": comment_id}


def _bad(order, repo):
    if not isinstance(order, dict) or order.get("kind") != "QUEUE_AGAIN":
        return "not a QUEUE_AGAIN order"
    pr = order.get("pr")
    if type(pr) is not int or pr < 1:
        return "no PR number"
    if not isinstance(order.get("head_sha"), str) or not SHA40.fullmatch(order["head_sha"]):
        return "no head sha"
    if not isinstance(order.get("key"), str) or not order["key"].strip():
        return "no key"
    if not isinstance(repo, str) or not repo.strip():
        return "no repo"
    return None


def _state(body):
    m = PAYLOAD.search(body or "")
    try:
        return json.loads(m.group(1)).get("state") if m else None
    except ValueError:
        return None


def execute(order, gh, repo, done=None):
    done = set() if done is None else done
    why = _bad(order, repo)
    if why:
        return _res(False, "bad_order", why)
    if order["key"] in done:
        return _res(True, "already_done", "this order was executed before")
    n = order["pr"]
    try:
        pr = gh.pr(repo, n)
        comments = gh.comments_of(repo, n)
    except Exception as e:      # whatever the read said, a read that failed checked nothing
        return _res(False, "not_checked", "%s: %s" % (type(e).__name__, e))
    if (pr or {}).get("state") != "open":
        return _res(False, "not_open", "PR %s is %s" % (n, (pr or {}).get("state")))
    if ((pr.get("head") or {}).get("sha")) != order["head_sha"]:
        return _res(False, "head_changed", "the order was for %s, the PR is at %s" % (order["head_sha"][:8], str((pr.get("head") or {}).get("sha"))[:8]))
    mine = sorted((c for c in comments if (c.get("user") or {}).get("login") == BOT and len(BOX.findall(c.get("body") or "")) == 1), key=lambda c: c["id"])
    if not mine:
        return _res(False, "no_box", "no comment of %s with the requeue box" % BOT)
    c = mine[-1]
    if _state(c["body"]) != "dequeued":
        return _res(False, "not_dequeued", "the payload of comment %s does not say dequeued" % c["id"], c["id"])
    try:
        gh.edit_comment(repo, c["id"], BOX.sub(lambda m: m.group(1) + "x" + m.group(2), c["body"], count=1))
        after = [x for x in gh.comments_of(repo, n) if x["id"] == c["id"]]
    except Exception as e:
        return _res(False, "not_checked", "%s: %s" % (type(e).__name__, e), c["id"])
    text = after[0]["body"] if after else ""
    if BOX.search(text) or not (TICKED.search(text) or "Requeue requested" in text):
        return _res(False, "edit_not_seen", "comment %s still has the unticked box (or is gone)" % c["id"], c["id"])
    done.add(order["key"])
    return _res(True, "requeue_requested" if "Requeue requested" in text else "ticked", "", c["id"])
