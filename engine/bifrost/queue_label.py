"""W6-2: the queue label by Dum-E. should_label is pure; label_queue_if_ready reads the PR and its checks through Dum-E and adds the label, never removes one.
LIMITS: reads are passed in as data; the source of READ lines is not wired here. Reply shapes of pr.get and commit.checks are NOT CHECKED on the real executor: parsing is tolerant (check runs under 'check_runs' or a bare list, head under 'head.sha' or 'head_sha', all inside 'detail' or at the top). No live label write was made. The check name is a parameter (default "Tests passed"), not wired per repo.
Fail closed: the newest run of the check on the head decides; a queued or in-progress newest run is not green. No PR author known = not_checked."""
import re

DEFAULT_LABEL = "queue"
_PASS = ("success",)  # as collector.py _PASS; every other conclusion is not green
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")      # row 2039: \Z, so a trailing newline is not a 40-hex head


def _newest_run(check_runs, name, head):
    """Newest run of this check name on this head, any status. A run not yet completed counts as newest unless it carries a started_at/created_at older than a completed run."""
    best, best_k = None, None
    for c in check_runs or []:
        if not isinstance(c, dict) or c.get("name") != name or c.get("head_sha") != head:
            continue
        if c.get("status") == "completed":
            k = c.get("completed_at") or ""
        else:
            k = c.get("started_at") or c.get("created_at") or "\uffff"
        if best is None or k >= best_k:
            best, best_k = c, k
    return best


def should_label(reads, check_runs, head_sha, check_name="Tests passed", author=None, label=DEFAULT_LABEL):
    """-> (bool, reason). True only with a read APPROVE on the exact head (reader not the author, no later CHANGES on that head) and a completed success check on that head."""
    if not isinstance(head_sha, str) or not _HEX40.match(head_sha):
        return False, "head is not a 40-hex sha"
    sha8 = head_sha[:8]
    # row 2039 (BIF-03): a record that carries a "head" is matched on the FULL 40-hex head only (a short or different head is refused, never matched on its first 8 hex);
    # a record with no "head" key at all is the old shape and is not counted (row 2049: every producer writes "head")
    on_head, short = [], 0
    for r in reads or []:
        if not isinstance(r, dict) or r.get("sha8") != sha8:
            continue
        if "head" not in r:
            if r.get("verdict") == "CHANGES":
                on_head.append(r)      # a head-less CHANGES still blocks: the safe side
            else:
                short += 1
        elif isinstance(r["head"], str) and _HEX40.match(r["head"]):
            if r["head"] == head_sha:
                on_head.append(r)
        elif r.get("verdict") == "CHANGES":
            on_head.append(r)      # a CHANGES whose head cannot be read still blocks: the safe side (only a CHANGES that names ANOTHER full head is ignored)
        else:
            short += 1
    if not on_head:
        return False, ("a read on head %s carries no full 40-hex head" % sha8) if short else "no read on head %s" % sha8
    approve = None
    for i, r in enumerate(on_head):
        if r.get("verdict") == "APPROVE" and r.get("reader") and r.get("reader") != author:
            approve = i
    if approve is None:
        return False, "no read APPROVE on head %s by a reader other than the author" % sha8
    if any(r.get("verdict") == "CHANGES" for r in on_head[approve + 1:]):
        return False, "a later read CHANGES on head %s" % sha8
    c = _newest_run(check_runs, check_name, head_sha)
    if c is None:
        return False, "check %r has no run on head %s" % (check_name, sha8)
    if c.get("status") != "completed":
        return False, "check %r newest run is %s (not completed) on head %s" % (check_name, c.get("status"), sha8)
    if c.get("conclusion") not in _PASS:
        return False, "check %r is %s on head %s" % (check_name, c.get("conclusion"), sha8)
    return True, "APPROVE on head %s and check %r success" % (sha8, check_name)


def _body(res):
    d = (res or {}).get("detail")
    return d if isinstance(d, (dict, list)) else res


def label_queue_if_ready(pr, reads, send=None, requester="queue_label", check_name="Tests passed", label=DEFAULT_LABEL):
    """-> {status: done|not_ready|not_checked, reason, head, labeled}. A failed read or errored op is not_checked and never labels; draft or closed never labels."""
    if send is None:
        from tower import dume_client
        send = dume_client.send
    ok = lambda r: (r or {}).get("status") in ("done", "noop")
    out = lambda s, why, head=None, lab=False: {"status": s, "reason": why, "head": head, "labeled": lab}
    r = send("pr.get", "code", pr, {}, requester, "queue-read:%s" % pr)
    p = _body(r)
    if not ok(r) or not isinstance(p, dict):
        return out("not_checked", "pr.get failed: %s" % str((r or {}).get("status"))[:40])
    head = (p.get("head") or {}).get("sha") if isinstance(p.get("head"), dict) else p.get("head_sha")
    if not isinstance(head, str) or not _HEX40.match(head):
        return out("not_checked", "pr.get gave no 40-hex head")
    if p.get("draft") or (p.get("state") not in (None, "open")):
        return out("not_ready", "PR is a draft or not open", head)
    user = p.get("user")
    author = user.get("login") if isinstance(user, dict) else p.get("author")
    if not isinstance(author, str) or not author:
        return out("not_checked", "pr.get gave no PR author: the non-author rule cannot be proven", head)
    r = send("commit.checks", "code", pr, {"sha": head}, requester, "queue-checks:%s:%s" % (pr, head[:8]))
    c = _body(r)
    runs = c.get("check_runs") if isinstance(c, dict) else c
    if not ok(r) or not isinstance(runs, list):
        return out("not_checked", "commit.checks failed or gave no check_runs list", head)
    go, why = should_label(reads, runs, head, check_name=check_name, author=author, label=label)
    if not go:
        return out("not_ready", why, head)
    r = send("issue.label.add", "code", pr, {"labels": [label]}, requester, "queue:%s:%s" % (pr, head[:8]))
    if not ok(r):
        return out("not_checked", "issue.label.add failed: %s" % str((r or {}).get("status"))[:40], head)
    return out("done", why, head, True)
