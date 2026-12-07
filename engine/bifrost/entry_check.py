"""W5-1b, Ready for Build -> Build entry check (design v2.0, "Stage 1 Ready for Build -> 2 Build"). Scripts only: nothing here asks a model, reads git or the board, or writes the ledger.
The caller (Dum-E) gathers the facts after PICKUP_REQUESTED and hands them in; the check decides and `build_event` makes the BUILD_ENTRY_CHECKED body for ledger.submit.
Checks: (1) the pickup came from Alan or from a logged Jarvis relay that quotes Alan, (2) queue order: the ticket is the top of the queue (with `queue_rows`, the top is the first queue row that passes its other gates; a row failing its own gate is skipped), (3) every ticket it depends on has merged (a dependency that was not read is NOT CHECKED, never "not merged"),
(4) file clash: no ticket in stages 2-4 touches a file this ticket names, (5) the claim names exactly one owner, (6) the five-item hash equals the one recorded at the Ready check, (7) the ready lint passed, (8) the REVIEW stamp is current, (9) the ticket names tests, (10) no file it adds is already on main (the last four give reason blocked), (11) the work is not already on main: a cited PR is merged (and none is open) or the done-check is on the issue, unless the row is a split (clark-plan #2125; only when `work_on_main` is given; reason blocked).
A fact that was not gathered fails its check as "not checked": never a pass. A failing check (2)(3)(4)(5)(6) gives reason "blocked", a clash (4) gives "clash" (the two reasons row T05 takes; clash wins).

    python3 -m bifrost.entry_check <facts.json>      exit 0 pass, 1 fail, 2 could not run; prints {"result", "reason", "failing", ...} as JSON"""
import json
import re
import sys

try:
    from . import regfile
except ImportError:      # run as a script: python3 engine/bifrost/entry_check.py
    import regfile

SHA = re.compile(r"[0-9a-f]{40}\Z")
NC = "not checked: "


def _unread_clash(r, unread):
    """Row 2200: why queue row `r` may not be picked while the rows in `unread` (skipped, gates not read) are ahead of it, or None. A skipped row whose files were not read is a clash; so is a shared file or a dependency on a skipped row."""
    if not unread:
        return None
    files, deps = r.get("files"), r.get("depends_on")
    mine = set(files) if isinstance(files, list) and all(isinstance(x, str) for x in files) else None
    for u in unread:
        if mine is None:
            return "file clash with skipped row %s cannot be told: the files of %s were not read" % (u["ticket"], r.get("ticket"))
        if u["files"] is None:
            return "file clash with skipped row %s cannot be told: its files were not read" % u["ticket"]
        if mine & set(u["files"]):
            return "same files as skipped row %s (%s)" % (u["ticket"], ", ".join(sorted(mine & set(u["files"]))))
        if isinstance(deps, list) and any(isinstance(d, dict) and str(d.get("ticket")) == u["ticket"] for d in deps):
            return "depends on skipped row %s" % u["ticket"]
    return None


def queue_walk(rows, ticket):
    """(top, not_checked_why, skipped, unread): walk `rows` (the facts of every queue row, in queue order) and return the first row that passes all its OTHER gates (every gate but queue_order).
    A row that truly FAILS one of them is skipped (it still reports its own failure for itself). The row of `ticket` itself, when reached, is the top: its own failures are reported by their own gates.
    Row 2200: a row with no failure but an unread gate ("not checked") is SKIPPED too, never picked, and listed in `unread` ({ticket, failing, files}; files None when not read), not in `skipped`. A row behind it is the top only if it
    has no clash with the files of the unread rows ahead (unreadable = clash) and does not depend on one: else it is skipped with that failure. Nothing passing -> (None, why or None).
    `skipped` is [{ticket, failing}] for each row skipped for a real failure before the top (or the ticket's own row), in queue order."""
    skipped, unread = [], []
    for r in rows:
        if not isinstance(r, dict):
            return None, "a queue row's facts are not a record", skipped, unread
        if str(r.get("ticket")) == str(ticket):
            return str(ticket), None, skipped, unread
        bad = entry_check(r, _queue_gate=False)["failing"]
        if not bad:
            clash = _unread_clash(r, unread)
            if clash is None:
                return str(r.get("ticket")), None, skipped, unread
            skipped.append({"ticket": str(r.get("ticket")), "failing": [{"check": "file_clash", "why": clash}]})
        elif all(str(x.get("why", "")).startswith(NC) for x in bad):
            fl = r.get("files")
            unread.append({"ticket": str(r.get("ticket")), "failing": bad, "files": list(fl) if isinstance(fl, list) and all(isinstance(x, str) for x in fl) else None})
        else:
            skipped.append({"ticket": str(r.get("ticket")), "failing": bad})
    if unread:
        return None, "no queue row ahead could be read: %s skipped, nothing is picked" % ", ".join(u["ticket"] for u in unread), skipped, unread
    return None, None, skipped, unread


def queue_top(rows, ticket):
    """(top, not_checked_why, skipped): queue_walk without the unread rows (see there). A row with only unread gates is skipped (row 2200), never the top and never a pass; the caller gets it from queue_walk."""
    top, why, skipped, _unread = queue_walk(rows, ticket)
    return top, why, skipped


def collect_queue_rows(queue, ticket, own, build, skip=lambda t: False):
    """The `queue_rows` fact, the ONE walk both fact gatherers use. queue: the ranked tickets, top first. own: the facts of `ticket` itself (the row where the walk ends). build(t): the facts of another queue row,
    made by the same code that builds the ticket's own facts. skip(t): True for a row that is not waiting any more (already picked, past stage 1). -> the facts in queue order up to the first row that decides the top
    (passes its other gates and clashes with no unread row ahead of it) or up to `ticket`; later rows do not matter and are never built. A row with only unread gates is kept in the list and the walk goes on (row 2200). None when `queue` is not a list or the ticket is not in it
    (the caller then keeps the old `queue_top` fact)."""
    if not isinstance(queue, list) or str(ticket) not in [str(x) for x in queue]:
        return None
    rows = []
    for x in (str(x) for x in queue):
        if x == str(ticket):
            rows.append(own)
            return rows
        if skip(x):
            continue
        r = build(x)
        rows.append(r)
        top, why, _sk, _un = queue_walk(rows, ticket)
        if top is not None or (why and not _un):
            return rows
    return rows


def entry_check(f, _queue_gate=True, head_reader=None):
    """f: ticket, head (the main sha the branch is cut from), pickup {by: "Alan"|"Jarvis", quote, actor, time, pr?}, queue_top, depends_on [{ticket, merged}], files [paths],
    busy [{ticket, stage, files}], open_pr_files (optional) {other row: {pr, files}}, claim {owners: [..]}, five_hash {now, ready}, lint {pass, codes}, stamp current|stale|none, tests [names], already_on_main [paths], work_on_main (optional) {open_branch_pr (a PR number or null), prs: [{pr, state merged|open|closed|not checked, date}], done_check, split}.
    -> {"result": "pass"|"fail", "reason": None|"blocked"|"clash", "failing": [{"check", "why"}], "skipped": [{"ticket", "failing"}], "head", "pr", "actor", "time"}: the last four echo the pickup, the same fields the exit
    check echoes; one that was not given is "not checked: ...", never invented. `pr` is "none yet" when the pickup says there is no PR (key present, value None).
    Row 2145: `branch` (optional, the branch the stage 1 row already has) + head_reader(ticket, f) -> its 40-hex head or None (the injected reader, e.g. head_source.as_head_reader; default None = no reader). A row WITH a branch is checked on that head:
    the result's `head` and `branch_head` are it. No reader, a None, a raise or a sha that is not 40 lowercase hex = failing check "branch_head" (NOT CHECKED, reason blocked) for that row only. A row without `branch` (key absent or None) is unchanged and never reads.
    The `branch` fact must be a non-blank str: any other present value ('', whitespace, 0, False, 5, bytes, list, dict ...) = failing check "branch_head" NOT CHECKED, and the reader is NOT called.
    Queue rows ahead (_queue_gate False) are not read. The reader writes nothing."""
    head, bad, skipped, unread_rows = f.get("head"), [], [], []
    clash_unread = False
    known = isinstance(head, str) and bool(SHA.match(head))
    bh = None
    has_branch = _queue_gate and f.get("branch") is not None      # only None / an absent key = "row without branch"
    if has_branch and not (isinstance(f["branch"], str) and f["branch"].strip()):
        bad.append({"check": "branch_head", "why": NC + "the branch fact is not a non-blank string (%s); the reader was not called" % type(f["branch"]).__name__})
    elif has_branch:
        try:
            bh = head_reader(f.get("ticket"), f) if callable(head_reader) else None
        except Exception as ex:
            bh, why_ = None, "the read of the branch head raised %s" % type(ex).__name__
        else:
            why_ = "no head reader was given" if not callable(head_reader) else "the head of branch %s was not read" % f["branch"]
        if not (isinstance(bh, str) and bool(SHA.match(bh))):
            bh = None
            bad.append({"check": "branch_head", "why": NC + why_})

    def no(check, why):
        bad.append({"check": check, "why": why})
    pk = f.get("pickup") if isinstance(f.get("pickup"), dict) else {}
    if not pk:
        no("pickup", NC + "no pickup record")
    elif pk.get("by") == "Alan":
        pass
    elif pk.get("by") == "Jarvis":
        if not (isinstance(pk.get("quote"), str) and pk["quote"].strip()):
            no("pickup", "a Jarvis relay must quote Alan")
    else:
        no("pickup", "the pickup is not from Alan or a logged Jarvis relay: %r" % (pk.get("by"),))
    if not known:
        no("head", NC + "the main head is not a full sha")
    if _queue_gate:
        top = f.get("queue_top")
        if isinstance(f.get("queue_rows"), list):      # the facts of every queue row: the top is the first row that passes its OTHER gates
            top, nc_why, skipped, unread_rows = queue_walk(f["queue_rows"], f.get("ticket"))
            if nc_why:
                no("queue_order", NC + nc_why)
            elif top is None:
                no("queue_order", "no row in the queue passes its gates, so there is no top of the queue")
        elif top is None:
            no("queue_order", NC + "the queue was not read")
        if top is not None and str(top) != str(f.get("ticket")):
            no("queue_order", "the top of the queue is %s, not this ticket" % top)
        if top is not None and str(top) == str(f.get("ticket")):      # row 2200: this ticket sits behind skipped unread rows: it passes its own checks incl. the clash with their files
            c = _unread_clash(f, unread_rows)
            if c:
                no("file_clash", c)
                clash_unread = True
    deps = f.get("depends_on")
    if not isinstance(deps, list):
        no("dependencies", NC + "the dependencies were not read")
    else:
        def is_unread(d):      # entry_facts writes a dependency it could not read as "not checked: ...": never "not merged"
            return isinstance(d, dict) and isinstance(d.get("merged"), str) and d["merged"].startswith(NC)
        unread = [str(d["ticket"]) for d in deps if is_unread(d)]
        open_ = [str(d.get("ticket")) for d in deps if not is_unread(d) and not (isinstance(d, dict) and d.get("merged") is True)]
        if open_:
            no("dependencies", "not merged: " + ", ".join(open_))
        if unread:
            no("dependencies", NC + "the dependencies were not read: " + ", ".join(unread))
    files, busy = f.get("files"), f.get("busy")
    clash = []
    if not isinstance(files, list) or not isinstance(busy, list):
        no("file_clash", NC + "the ticket's files or the tickets in stages 2-4 were not read")
    else:
        mine = set(files)
        for b in busy:
            if isinstance(b, dict) and str(b.get("ticket")) != str(f.get("ticket")) and mine & set(b.get("files") or []):
                clash.append("%s (%s)" % (b.get("ticket"), ", ".join(sorted(mine & set(b["files"])))))
        opr = f.get("open_pr_files")
        if isinstance(opr, dict):      # open pull requests of other rows, whatever their stage; the ticket's own is not compared with itself
            for row_, o in sorted(opr.items(), key=lambda kv: str(kv[0])):
                if str(row_) != str(f.get("ticket")) and isinstance(o, dict) and mine & set(o.get("files") or []):
                    clash.append("%s open pull request #%s (%s)" % (row_, o.get("pr"), ", ".join(sorted(mine & set(o["files"]))[:3])))
        if clash:
            no("file_clash", "same files as: " + "; ".join(clash))
    owners = (f.get("claim") or {}).get("owners") if isinstance(f.get("claim"), dict) else None
    if not isinstance(owners, list):
        no("claim", NC + "the claim was not read")
    elif len(set(owners)) != 1:
        no("claim", "the claim names %d owners, it must name one" % len(set(owners)))
    h = f.get("five_hash") if isinstance(f.get("five_hash"), dict) else {}
    if not h.get("now") or not h.get("ready") or any(isinstance(h[k], str) and h[k].startswith(NC) for k in ("now", "ready")):      # entry_facts writes an unread hash as "not checked: ...": never a changed hash
        no("hash_matches", NC + "a five-item hash was not read")
    elif h["now"] != h["ready"]:
        no("hash_matches", "the five-item section changed since the Ready check")

    lint = f.get("lint")
    if not (isinstance(lint, dict) and isinstance(lint.get("pass"), bool)):
        no("lint", NC + "the ready lint verdict was not read")
    elif not lint["pass"]:
        no("lint", "the ready lint failed: " + ", ".join(str(c) for c in (lint.get("codes") or [])))
    stamp = f.get("stamp")
    if stamp not in ("current", "stale", "none"):
        no("review_stamp", NC + "the REVIEW stamp was not read")
    elif stamp == "none":
        no("review_stamp", "no REVIEW stamp")
    elif stamp == "stale":
        no("review_stamp", "the REVIEW stamp is stale (the body changed after it)")
    tests = f.get("tests")
    if not isinstance(tests, list):
        no("named_tests", NC + "the ticket's named tests were not read")
    elif not [t for t in tests if isinstance(t, str) and t.strip()]:
        no("named_tests", "the ticket names no tests")
    onmain = f.get("already_on_main")
    if not isinstance(onmain, list):
        no("files_on_main", NC + "the files the ticket adds were not compared with main")
    elif onmain:
        no("files_on_main", "already on main: " + ", ".join(str(x) for x in onmain))

    if "work_on_main" in f:
        w = f["work_on_main"]
        prs = w.get("prs") if isinstance(w, dict) and isinstance(w.get("prs"), list) else None
        if isinstance(w, dict) and isinstance(w.get("open_branch_pr"), int) and not isinstance(w.get("open_branch_pr"), bool):
            no("work_on_main", "branch row-%s holds an open PR / the work is already a PR (#%s)" % (f.get("ticket"), w["open_branch_pr"]))
        isint = lambda v: isinstance(v, int) and not isinstance(v, bool)
        wrong = [k for k, ok in (("open_branch_pr", lambda v: v is None or isint(v)), ("done_check", lambda v: isinstance(v, bool)), ("split", lambda v: isinstance(v, bool))) if isinstance(w, dict) and not ok(w.get(k))]
        if wrong:
            no("work_on_main", NC + "wrong type for " + ", ".join(wrong) + " in the merged-prs entry")
        elif prs is None or not all(isinstance(x, dict) for x in prs):
            no("work_on_main", NC + "PR state of the cited PRs not read")
        elif not all(isint(x.get("pr")) for x in prs):
            no("work_on_main", NC + "a cited PR number is not a number")
        elif [x for x in prs if x.get("state") not in ("merged", "open", "closed")]:
            no("work_on_main", "NOT CHECKED: PR state of #%s not read" % [x for x in prs if x.get("state") not in ("merged", "open", "closed")][0].get("pr"))
        elif not w.get("split"):
            merged, opened = [x for x in prs if x.get("state") == "merged"], [x for x in prs if x.get("state") == "open"]
            if w.get("done_check") is True:
                no("work_on_main", "work already on main: done-check on the issue")
            elif merged and not opened:
                last = max(merged, key=lambda x: x.get("pr") or 0)
                no("work_on_main", "work already on main: PR #%s merged %s" % (last.get("pr"), last.get("date")))

    def echo(v, what):
        return v if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip() else NC + what + " not given"
    pr = "none yet" if "pr" in pk and pk["pr"] is None else echo(pk.get("pr"), "the PR")
    out = {"result": "fail" if bad else "pass", "reason": None if not bad else ("clash" if clash or clash_unread else "blocked"), "failing": bad, "skipped": skipped,
           "head": head if known else NC + "no head", "pr": pr, "actor": echo(pk.get("actor"), "the actor"), "time": echo(pk.get("time"), "the time")}
    if unread_rows:      # row 2200: each unread queue row skipped is named by ONE NOT CHECKED line; none is ever picked
        out["unread_skipped"] = [{"ticket": u["ticket"], "failing": u["failing"]} for u in unread_rows]
        out["not_checked_lines"] = [NC + "queue row %s skipped, its gates were not read (%s)" % (u["ticket"], ", ".join(str(x["check"]) for x in u["failing"])) for u in unread_rows]
    if has_branch:      # row 2145: the branch head is the head of this row's check
        out["branch_head"] = bh if bh else NC + "no branch head"
        if bh:
            out["head"] = bh
    return out


FACT_NAMES = {"lint": "lint", "named_tests": "named tests", "review_stamp": "stamp on exact hash", "files_on_main": "files on main"}


def digest_lines(ticket, got):
    """The digest lines for a refused entry (text approved by Jarvis, ticket 1803): one 'ENTRY BLOCKED <ticket>: <fact> not checked or failed' per failing fact, the fact being
    lint | named tests | stamp on exact hash | files on main. Other failing checks give no line here; a passing entry gives none."""
    seen = {x.get("check") for x in got.get("failing") or [] if isinstance(x, dict)}
    return ["ENTRY BLOCKED %s: %s not checked or failed" % (ticket, name) for check, name in FACT_NAMES.items() if check in seen]


def build_event(got):
    """The BUILD_ENTRY_CHECKED event body for ledger.submit, pass and fail alike: the PR, head, actor and time of the pickup go in `evidence`, as in BUILD_EXIT_CHECKED.
    A fail carries `reason` (blocked | clash) so row T05 takes it and the ticket stays in Ready for Build."""
    ev = {"type": "BUILD_ENTRY_CHECKED", "result": got["result"], "head": got["head"], "evidence": {"pr": got["pr"], "actor": got["actor"], "time": got["time"]}}
    if got["result"] == "fail":
        ev["reason"] = got["reason"]
    ev["skipped"] = got.get("skipped") or []      # always present: queue rows skipped for failing their own gate, with the reasons ([] when none)
    return ev


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(argv) != 1:
            raise ValueError("usage: python3 -m bifrost.entry_check <facts.json>")
        f = json.loads(regfile.read_regular_text(argv[0]))
        if not isinstance(f, dict):
            raise ValueError("the facts file must hold a JSON object")
        got = entry_check(f)
    except (ValueError, OSError, TypeError, AttributeError) as e:      # a fact of the wrong type (an unhashable owner or file) is 'could not run' (2), never a traceback that reads as a fail (1)
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(json.dumps(got, sort_keys=True))
    return 0 if got["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
