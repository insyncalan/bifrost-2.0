#!/usr/bin/env python3
"""queue_tick --kv [--state DIR] [--check-name NAME] [--repo REPO] [--reader-rule exact|same_name] [--apply]: the live caller of the `queue` label (row 1887, G11 R2).
For every KV row at engine stage 4 (Ready to Merge) with an integer `pr`, not in rework and not held, the tick reads the PR (pr.get), its checks (commit.checks) and its comments (issue.comments.list) through the injected send and decides the READ with live_gates.open_gates: the row's read_record plus the READ and RETRACTED comments, owner and PR author excluded, newest read wins (CHANGES wins a tie), a retraction withdraws the APPROVE, a read on another head is stale. The `queue` label is added only when that read gate is pass AND the check of --check-name is green on the head. Right before issue.label.add (--apply) the head is read AGAIN with pr.get; a head that moved = not_ready, no label.
The KV holds ONE read (read_record); the other reads and the retractions come from issue.comments.list. A comments read not shown complete = NOT CHECKED (never a pass). A reader who is the row owner, or the PR author by --reader-rule, loses the record (comments may still decide).
Held = a truthy `hold`, a `stopped` field or work == 'hold'. A stage-4 row without an integer pr is not touched. A row outside the stage rules or a key whose read failed = NOT CHECKED (exit 2). A row with no read_record is not_ready without any call.
Dry by default: the PR and the checks are read through the injected send, the label call is NOT made (the line says `would label`). --apply calls issue.label.add through the injected send and remembers the key queue:<pr>:<head8> in <STATE>/queue-done.json; a rerun skips a key in that file without any call. --apply needs --state. The tick never writes the KV, never writes a ledger event and never removes a label.
Output: one line per row `queue <ticket> pr <n> <done|would label|not_ready|not_checked|REFUSED> <reason>` and a last line `queue tick labelled=N would=N not_ready=N not_checked=N refused=N`.
Exit 0 = every row done or not ready, 1 = a rule refused a read_record (REFUSED), 2 = anything NOT CHECKED (a row, the KV, the done file, a client that failed).
LIMIT: the real reply shapes of pr.get, commit.checks, issue.comments.list and issue.label.add, the op name issue.comments.list, and whether Dum-E takes REPO as its repo argument, are NOT CHECKED here (no live run)."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import gh_facts, kv_ledger, live_gates, qa_reads, queue_label, read_record  # noqa: E402

NAME = "queue-tick"
REQUESTER = "queue_tick"
DEFAULT_CHECK = "engine"                      # this repo's Mergify check (.mergify.yml); clark's is "Tests passed" (pass it by flag)
DEFAULT_REPO = "insyncalan/bifrost-2.0"       # the repo handed to every dume op; queue_label itself always says "code" (the clark repo)
READER_RULE = "same_name"                         # open question 1: "exact" = queue_label.should_label (reader text != PR author), "same_name" = qa_reads.same_name (whole word)
DONE_FILE = "queue-done.json"


def held(row):
    return bool(row.get("hold")) or row.get("stopped") is not None or row.get("work") == "hold"


def candidates(rows):
    """PURE. ([(ticket, pr, row)] at engine stage 4, not rework, not held, integer pr; [NOT CHECKED lines]) in ticket order. Other rows are not touched."""
    out, nc = [], []
    stages, outside = kv_ledger.engine_stages_split(rows)
    nc.extend(kv_ledger.outside_lines(outside))
    for t in sorted(stages, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        pr = r.get("pr")
        if stages[t] != 4 or r.get("sub_state") == "rework" or held(r) or isinstance(pr, bool) or not isinstance(pr, int):
            continue
        out.append((str(t), pr, r))
    return out, nc


def reads_of(row):
    """PURE. (reads, None) | (None, 'NOT CHECKED: ...') | (None, 'REFUSED: ...'). No read_record = ([], None) = no read, never a pass. The one read has the shape should_label takes: {sha8, verdict, reader, id, ts}."""
    rr = row.get("read_record")
    if rr is None:
        return [], None
    if not isinstance(rr, dict):
        return None, read_record.NC + "the read_record is not an object"
    sha8, verdict = rr.get("sha8"), rr.get("verdict")
    if not (isinstance(sha8, str) and len(sha8) == 8):
        return None, read_record.NC + "the read_record has no 8-character sha8"
    if verdict not in read_record.VERDICTS:
        return None, read_record.REF + "verdict %r is not APPROVE or CHANGES" % (verdict,)
    by = read_record.clean_name(rr.get("by"))
    if by is None:
        return None, read_record.NC + "the read_record has no plain reader login"
    commenter = read_record.norm_name(rr.get("commenter"))
    if commenter is None:
        return None, read_record.NC + "the read_record has no commenter (the gate does not count it)"
    if commenter != by.casefold():
        return None, read_record.REF + "commenter %s is not the reader %s: the gate does not count the record" % (rr.get("commenter"), by)
    at = read_record.at_value(rr.get("at"))
    if at is None:
        return None, read_record.NC + "the read_record has no readable at"
    return [{"sha8": sha8, "verdict": verdict, "reader": by, "id": "rr:%s:%s" % (sha8, int(at)), "ts": int(at)}], None


def load_done(state):
    """-> set of keys; a missing file = empty; an unreadable one raises ValueError (NOT CHECKED: idempotency cannot be proven)."""
    if not state:
        return set()
    p = Path(state) / DONE_FILE
    if not p.exists():
        return set()
    try:
        v = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise ValueError("the done file cannot be read: %s" % type(e).__name__)
    if not isinstance(v, list) or not all(isinstance(k, str) for k in v):
        raise ValueError("the done file is not a list of keys")
    return set(v)


def save_done(state, keys):
    p = Path(state) / DONE_FILE
    tmp = p.with_name(DONE_FILE + ".tmp")
    tmp.write_text(json.dumps(sorted(keys)))
    os.replace(tmp, p)


def _author(res):
    d = (res or {}).get("detail")
    p = d if isinstance(d, dict) else res
    u = p.get("user") if isinstance(p, dict) else None
    return u.get("login") if isinstance(u, dict) else (p.get("author") if isinstance(p, dict) else None)


def _body(res):
    d = (res or {}).get("detail")
    return d if isinstance(d, (dict, list)) else res


def _ok(res):
    return (res or {}).get("status") in ("done", "noop")


def _pr_view(res):
    """PURE. (head, author, why_not_open, why_unread): head = the 40-hex sha of the PR read, author = its login or None, why_not_open = text when draft or not open, why_unread = text when the read cannot be used."""
    p = _body(res)
    if not _ok(res) or not isinstance(p, dict):
        return None, None, None, "pr.get failed: %s" % str((res or {}).get("status"))[:40]
    p = p["pr"] if isinstance(p.get("pr"), dict) else p
    head = (p.get("head") or {}).get("sha") if isinstance(p.get("head"), dict) else p.get("head_sha")
    if not isinstance(head, str) or not queue_label._HEX40.match(head):
        return None, None, None, "pr.get gave no 40-hex head"
    user = p.get("user")
    author = user.get("login") if isinstance(user, dict) else p.get("author")
    author = author if isinstance(author, str) and author else None
    state = "PR is a draft or not open" if p.get("draft") or p.get("state") not in (None, "open") else None
    return head, author, state, None


def _comments(res):
    """PURE. (list of every issue-comment object, None) | (None, why). Every comment is kept (a RETRACTED line is not a READ line and must reach live_gates); a read not shown complete is not usable."""
    rd = gh_facts.detail_of(res)
    why = gh_facts.comments_why(res, rd)
    if why:
        return None, why
    items = rd.get("last") if isinstance(rd, dict) and "last" in rd else rd.get("comments") if isinstance(rd, dict) else rd
    if not isinstance(items, list):
        return None, "the comments layout is not readable"
    return [c for c in items if isinstance(c, dict)], None


def _record_excluded(row, author, reader_rule):
    """PURE. why text when the reader of the row's read_record may not read this row, else None: the row owner (always, folded as live_gates folds names) or the PR author (reader_rule: exact = same text, same_name = whole word). open_gates does not apply these to a read_record, only to comments."""
    rr = row.get("read_record")
    by = read_record.clean_name(rr.get("by")) if isinstance(rr, dict) else None
    if by is None:
        return None
    owners = live_gates._names(row.get("owner")) or set()
    if by.casefold() in owners:
        return "the reader %s is the row owner" % by
    if author and (qa_reads.same_name(by, author) if reader_rule == "same_name" else by == author):
        return "the reader %s is the PR author" % by
    return None


def decide(row, pr, send, repo, check_name, reader_rule, now, nonce, apply, label=queue_label.DEFAULT_LABEL):
    """-> (status, reason, head): status done | not_ready | not_checked. The reader gate is live_gates.open_gates over the facts of the PR (pr.get, commit.checks, issue.comments.list through send) and the row (read_record, owner); the check of check_name must also be green on that head (queue_label.should_label); with apply the head is read AGAIN with pr.get right before issue.label.add and a head that moved gives not_ready, no label."""
    call = lambda op, payload, key: send(op, repo, pr, payload, REQUESTER, key)
    out = lambda st, why, head=None: (st, why, head)
    head, author, closed, why = _pr_view(call("pr.get", {}, "queue-read:%s:%d" % (pr, nonce)))
    if why:
        return out("not_checked", why)
    if closed:
        return out("not_ready", closed, head)
    if author is None:
        return out("not_checked", "pr.get gave no PR author: the non-author rule cannot be proven", head)
    r = call("commit.checks", {"sha": head}, "queue-checks:%s:%s:%d" % (pr, head[:8], nonce))
    c = _body(r)
    runs = c.get("check_runs") if isinstance(c, dict) else c
    if not _ok(r) or not isinstance(runs, list):
        return out("not_checked", "commit.checks failed or gave no check_runs list", head)
    comments, why = _comments(call("issue.comments.list", {}, "queue-comments:%s:%s:%d" % (pr, head[:8], nonce)))
    if why:
        return out("not_checked", "issue.comments.list: " + why, head)
    bad = _record_excluded(row, author, reader_rule)
    rowx = dict(row)
    if bad:
        rowx.pop("read_record", None)      # an excluded reader's record is not a read; comments may still decide
    facts = dict(pr=pr, head_sha=head, pr_author=author, reads=comments, checks={"runs": [], "statuses": []})
    g = live_gates.open_gates(rowx, facts, now)
    if not g:
        return out("not_checked", "the row has no open-PR stage for live_gates", head)
    rg, basis = g["gates"]["read"], g["basis"]["read"]
    if rg != "pass":
        basis = basis[len("not checked: "):] if basis.startswith("not checked: ") else basis
        st = "not_checked" if rg == live_gates.NC and not bad and "was retracted" not in basis else "not_ready"      # a retracted APPROVE = no read yet, not a read that failed
        return out(st, ("%s; %s" % (bad, basis)) if bad else basis, head)
    go, why = queue_label.should_label([{"sha8": head[:8], "verdict": "APPROVE", "reader": "live_gates"}], runs, head, check_name=check_name, author=author)
    if not go:
        return out("not_ready", why, head)
    why = "%s; check %r success" % (basis, check_name)
    if not apply:
        return out("done", why, head)
    head2, _, _, why2 = _pr_view(call("pr.get", {}, "queue-reread:%s:%s:%d" % (pr, head[:8], nonce)))
    if why2:
        return out("not_checked", "re-read before the label: " + why2, head)
    if head2 != head:
        return out("not_ready", "head moved %s -> %s after the read, no label" % (head[:8], head2[:8]), head)
    r = call("issue.label.add", {"labels": [label]}, "queue:%s:%s" % (pr, head[:8]))
    if not _ok(r):
        return out("not_checked", "issue.label.add failed: %s" % str((r or {}).get("status"))[:40], head)
    return out("done", why, head)


def run(rows, send, apply=False, check_name=DEFAULT_CHECK, repo=DEFAULT_REPO, done=(), reader_rule=READER_RULE, label=queue_label.DEFAULT_LABEL, failed=(), now=None):
    """-> {lines, rc, labelled, would, not_ready, not_checked, refused, keys}. send is the injected Dum-E function send(op, repo, target, payload, requester, key): the ONLY way out; no GitHub client here.
    Dry (apply not exactly True): issue.label.add is never sent and the head is not re-read. keys = the new done keys (apply only). Never writes the KV."""
    apply = apply is True
    now = time.time() if now is None else now
    cands, nc = candidates(rows)
    lines, keys = [], set()
    cnt = dict(labelled=0, would=0, not_ready=0, not_checked=0, refused=0)
    for x in list(failed) + nc:
        lines.append(x)
        cnt["not_checked"] += 1
    for t, pr, row in cands:
        head = "queue %s pr %s " % (t, pr)
        reads, why = reads_of(row)
        if why is not None:
            kind = "REFUSED" if why.startswith(read_record.REF) else "not_checked"
            cnt["refused" if kind == "REFUSED" else "not_checked"] += 1
            lines.append(head + kind + " " + why.split(": ", 1)[1])
            continue
        if not reads:
            cnt["not_ready"] += 1
            lines.append(head + "not_ready no read_record on the row")
            continue
        if "queue:%s:%s" % (pr, reads[0]["sha8"]) in done:
            lines.append(head + "done already labelled (done file), no call")
            continue
        try:
            st, reason, hsha = decide(row, pr, send, repo, check_name, reader_rule, now, int(now), apply, label)
        except Exception as e:  # a client that raises: this ticket only
            st, reason, hsha = "not_checked", "the client raised %s" % type(e).__name__, None
        if st == "done" and apply:
            cnt["labelled"] += 1
            keys.add("queue:%s:%s" % (pr, hsha[:8]))
            lines.append(head + "done " + reason)
        elif st == "done":
            cnt["would"] += 1
            lines.append(head + "would label " + reason)
        elif st == "not_ready":
            cnt["not_ready"] += 1
            lines.append(head + "not_ready " + reason)
        else:
            cnt["not_checked"] += 1
            lines.append(head + "not_checked " + reason)
    lines.append("queue tick labelled=%(labelled)d would=%(would)d not_ready=%(not_ready)d not_checked=%(not_checked)d refused=%(refused)d" % cnt)
    rc = 2 if cnt["not_checked"] else (1 if cnt["refused"] else 0)
    return dict(cnt, lines=lines, rc=rc, keys=keys)


def main(argv=None, send=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--state", help="directory of queue-done.json (needed for --apply)")
    ap.add_argument("--check-name", default=DEFAULT_CHECK)
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--reader-rule", choices=("exact", "same_name"), default=READER_RULE)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if a.apply and not a.state:
        print("usage: --apply needs --state DIR (the done file)", file=sys.stderr)
        return 2
    try:
        done = load_done(a.state)
    except ValueError as e:
        print("NOT CHECKED: %s" % e, file=sys.stderr)
        return 2
    if send is None:
        try:
            from tower import dume_client
            send = dume_client.send
        except ImportError:
            print("NOT CHECKED: the Dum-E client is not available here (tower python only)", file=sys.stderr)
            return 2
    kvl = kv_ledger.cli_open(NAME)
    if kvl is None:
        return 2
    try:
        rows = kvl.rows()
        failed = kvl.failed_lines()
    except kv_ledger.NotChecked as e:
        print(str(e), file=sys.stderr)
        return 2
    finally:
        kvl.close()
    rep = run(rows, send, apply=a.apply, check_name=a.check_name, repo=a.repo, done=done, reader_rule=a.reader_rule, failed=failed)
    print("\n".join(rep["lines"]))
    if a.apply and rep["keys"]:
        try:
            save_done(a.state, done | rep["keys"])
        except OSError as e:
            print("NOT CHECKED: the done file was not written (%s): a rerun may label again (Dum-E dedups by key)" % type(e).__name__, file=sys.stderr)
            return 2
    return rep["rc"]


if __name__ == "__main__":
    sys.exit(main())
