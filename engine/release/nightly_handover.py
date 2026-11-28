"""P12: the nightly hand-over, the two steps nobody does after clark's nightly test run. Every GitHub fact goes through the injected
`request(op, payload) -> result dict` (status done|noop|failed|conflict, detail{...}; the words of a failure are in detail.error, as in dume_steps.py),
so this file sends nothing itself. The request is bound to ONE repo by its maker (dume_steps.dume_request): A runs on code, B on plan; `repo` here only names it.
A) shard_times_pr: the newest finished scheduled Tests run on main -> its artifact `shard-times` (run.artifact.download into <root>/<run id>) -> one pull request that brings
   dev/tools/shard_times.txt to main (branch shard-times-<run id>). B) file_flaky_tickets: one issue per ticket of flaky_quarantine.py --tickets, put on the board with
   Release "Tech Debt - Priority" (project.item.add, then project.field.set by field and option NAME, the form dume_consumer.resolve_field_names resolves).
Result words: done | noop | not run (never a pass) | failed (with detail.error).
LIMIT (red nightly): the artifact of a RED nightly is still the measured times, so the run's conclusion does not stop the pull request; it is recorded in the result ("conclusion").
LIMIT (library only): no CLI and no tower wiring; that is a later step.
LIMIT (Dum-E, 27-11): (1) git.commit.files takes branch shard-times-<run id> with exactly one file, dev/tools/shard_times.txt; the consumer cannot check that base_sha is the head of main (that would be a new read), so base_sha = commit.get main is the caller's word, not a check.
  (2) project.item.add and project.field.set carry the issue number as the request TARGET: this code calls request(op, payload, target), the optional third argument of dume_steps.dume_request (dume_client.send takes target). A `request` without a third argument cannot be used here.
  (3) ledger release
  "none" of a ticket is not sent (the ledger row may not exist yet). (4) run.list/pr.search/issue.list answers are read from detail.runs / detail.prs / detail.issues; a list that is not complete is "not checked", never "none"."""
import argparse
import json
import os
import re
import sys

ARTIFACT_ROOT = os.path.expanduser("~/wo/state/releases")      # the one folder run.artifact.download may write into (dume_queue.ARTIFACT_ROOT)
RELEASE = "Tech Debt - Priority"
TIMES_PATH = "dev/tools/shard_times.txt"


def _why(res):
    """The words of a failed result: the consumer puts them in detail.error."""
    return str(((res or {}).get("detail") or {}).get("error") or (res or {}).get("error") or "")


def _ok(res):
    return (res or {}).get("status") in ("done", "noop")


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _has_time_line(text):
    """The weakest safe rule: at least one line `<name> <seconds>` (the reader, dev/run_tests.py shard_weights of the code repo, splits at the first space, skips names
    starting with #, and takes seconds that fullmatch \\d+(\\.\\d+)?). Other lines are skipped by that reader too, so they are not refused here."""
    for ln in text.splitlines():
        name, _, secs = ln.partition(" ")
        if name and not name.startswith("#") and re.fullmatch(r"\d+(\.\d+)?", secs.strip()):
            return True
    return False


def shard_times_pr(request, read_file=_read, write_file=_write, repo="code", by="", root=ARTIFACT_ROOT, workflow="tests.yml", artifact="shard-times"):
    sent = []
    out = {"result": "", "run_id": None, "branch": None, "pr": None, "conclusion": None, "sent": sent}

    def ask(op, payload):
        sent.append(op)
        return request(op, payload) or {}

    def stop(result, why, res=None):
        out.update(result=result, why=why)
        return out

    res = ask("run.list", {"workflow": workflow, "branch": "main", "event": "schedule", "status": "completed", "per_page": 10})
    if not _ok(res):
        return stop("failed", _why(res) or "run.list %s" % res.get("status"))
    done = [r for r in (res.get("detail") or {}).get("runs") or [] if r.get("status") == "completed" and r.get("conclusion")]
    if not done:
        return stop("not run", "no finished scheduled run of %s on main in the list" % workflow)
    run = max(done, key=lambda r: r.get("created_at") or "")
    rid = run["id"]
    branch = "shard-times-%d" % rid
    out.update(run_id=rid, branch=branch, conclusion=run.get("conclusion"))
    dest = "%s/%d" % (root.rstrip("/"), rid)
    res = ask("run.artifact.download", {"run_id": rid, "name": artifact, "dest_dir": dest})
    if not _ok(res):
        why = _why(res)
        return stop("not run" if re.search(r"artifact .*not found", why) else "failed", why or "run.artifact.download %s" % res.get("status"))
    if "shard_times.txt" not in [f.get("name") for f in (res.get("detail") or {}).get("files") or []]:
        return stop("not run", "artifact %s of run %d holds no shard_times.txt" % (artifact, rid))
    src = dest + "/shard_times.txt"
    text = read_file(src)
    if not text.strip():
        return stop("not run", "shard_times.txt of run %d is empty" % rid)
    if not _has_time_line(text):
        return stop("not run", "shard_times.txt of run %d has no line \"<test file> <seconds>\"" % rid)
    res = ask("pr.search", {"query": branch, "state": "all"})
    if not _ok(res):
        return stop("failed", _why(res) or "pr.search %s" % res.get("status"))
    d = res.get("detail") or {}
    if d.get("complete") is False:
        return stop("failed", "pr.search is not complete: not checked")
    for p in d.get("prs") or []:
        if branch in (p.get("title") or ""):
            out["pr"] = p.get("number")
            return stop("noop", "a pull request for %s exists (#%s)" % (branch, p.get("number")))
    res = ask("commit.get", {"ref": "main"})
    base = (res.get("detail") or {}).get("sha")
    if not _ok(res) or not base:
        return stop("failed", _why(res) or "commit.get main gave no sha")
    msg = dest + "/commit-message.txt"
    title = "%s: refresh dev/tools/shard_times.txt from nightly run %d" % (branch, rid)
    write_file(msg, title + "\n")
    res = ask("git.commit.files", {"base_sha": base, "branch": branch, "message_file": msg, "files": {TIMES_PATH: src}})
    if not _ok(res):
        return stop("failed", _why(res) or "git.commit.files %s" % res.get("status"))
    body = ("The measured times of the Ubuntu shards of scheduled run %d (conclusion: %s), from its artifact %s. One file: %s." % (rid, run.get("conclusion"), artifact, TIMES_PATH))
    res = ask("pr.create", {"head": branch, "base": "main", "title": title, "body": body})
    if not _ok(res):
        return stop("failed", _why(res) or "pr.create %s" % res.get("status"))
    out["pr"] = (res.get("detail") or {}).get("number")
    return stop("done" if res.get("status") == "done" else "noop", "")


def file_flaky_tickets(request, tickets, repo="plan", by="", project=3):
    got = {"filed": [], "already": [], "failed": []}
    todo = [t for t in tickets if t.get("title")]
    if not todo:
        return got
    res = request("issue.list", {"state": "open"}) or {}
    d = res.get("detail") or {}
    if not _ok(res) or d.get("complete") is False or (d.get("count") or 0) > (d.get("rows_shown") or 0):
        why = _why(res) or "the open issue list is not complete: not checked"
        got["failed"] = [{"title": t["title"], "why": why} for t in todo]
        return got
    open_by_title = {i.get("title"): i.get("number") for i in d.get("issues") or []}
    for t in todo:
        title = t["title"]
        if title in open_by_title:
            got["already"].append({"title": title, "number": open_by_title[title]})
            continue
        made = request("issue.create", {"title": title, "body": t.get("body") or ""}) or {}
        n = (made.get("detail") or {}).get("number")
        if not _ok(made) or not isinstance(n, int):
            got["failed"].append({"title": title, "why": _why(made) or "issue.create %s" % made.get("status")})
            continue
        open_by_title[title] = n
        added = request("project.item.add", {"project": project}, n) or {}
        item = (added.get("detail") or {}).get("item_id")
        if not _ok(added) or not item:
            got["failed"].append({"title": title, "number": n, "why": _why(added) or "project.item.add gave no item id"})
            continue
        setf = request("project.field.set", {"project": project, "item_id": item, "field": "Release", "value": t.get("release") or RELEASE}, n) or {}
        if not _ok(setf):
            got["failed"].append({"title": title, "number": n, "why": _why(setf) or "project.field.set %s" % setf.get("status")})
            continue
        got["filed"].append({"title": title, "number": n, "item_id": item})
    return got


def _flaky(a, request):
    try:
        with open(a.tickets, encoding="utf-8") as f:
            doc = json.load(f)
        doc = doc.get("tickets") if isinstance(doc, dict) else doc
        if not isinstance(doc, list) or not all(isinstance(t, dict) and t.get("title") for t in doc):
            raise ValueError("no tickets list (each ticket needs a title)")
    except (OSError, ValueError) as e:
        print("not checked: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    if not a.send:
        for t in doc:
            print("would file: %s (Release %s)" % (t["title"], t.get("release") or RELEASE))
        return 0
    got = file_flaky_tickets(request, doc, repo=a.repo, by=a.requester)
    for x in got["failed"]:
        print("failed: %s: %s" % (x["title"], x["why"]), file=sys.stderr)
    print("flaky tickets: filed %d, already %d, failed %d" % (len(got["filed"]), len(got["already"]), len(got["failed"])))
    return 1 if got["failed"] else 0


def _shard_times(a, request, read_file, write_file):
    if not a.send:
        if not a.run_id:
            print("not checked: no --run-id given and a dry run asks nobody", file=sys.stderr)
            return 2
        print("would send: shard-times for run %d, branch shard-times-%d, one pull request (nothing sent)" % (a.run_id, a.run_id))
        return 0
    ask = request
    if a.run_id:
        def ask(op, payload, *t):
            res = request(op, payload, *t) or {}
            if op == "run.list" and isinstance(res.get("detail"), dict):
                res = dict(res, detail=dict(res["detail"], runs=[r for r in res["detail"].get("runs") or [] if r.get("id") == a.run_id]))
            return res
    try:
        got = shard_times_pr(ask, read_file=read_file, write_file=write_file, repo=a.repo, by=a.requester)
    except (OSError, ValueError) as e:   # ValueError holds UnicodeDecodeError: a file that is not UTF-8
        print("not checked: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    print("shard-times: %s run %s branch %s pr %s%s" % (got["result"], got["run_id"], got["branch"], ("#%s" % got["pr"]) if got["pr"] else "-", (" (%s)" % got["why"]) if got.get("why") else ""))
    if got["result"] == "not run":
        print("not checked: %s" % got["why"], file=sys.stderr)
    return {"done": 0, "noop": 0, "not run": 2}.get(got["result"], 1)


def main(argv=None, request=None, read_file=_read, write_file=_write):
    """`flaky-tickets --tickets FILE [--repo plan|code] [--send]` (tickets.json of clark's flaky_quarantine.py; --repo default plan) or
    `shard-times [--run-id N] [--repo code] [--send]` (--repo default code). DRY by default (prints what it would do, sends nothing).
    --send goes through dume_steps.dume_request. Exit 2 "not checked" (input unreadable, no run / no list; shard-times dry needs --run-id), 1 a step failed, else 0. No token here."""
    ap = argparse.ArgumentParser(description="Nightly hand-over steps; dry unless --send.")
    ap.add_argument("cmd", choices=["flaky-tickets", "shard-times"])
    ap.add_argument("--tickets")
    ap.add_argument("--run-id", type=int)
    ap.add_argument("--repo", choices=["plan", "code"])
    ap.add_argument("--requester", default="jarvis")
    ap.add_argument("--send", action="store_true")
    a = ap.parse_args(argv)
    a.repo = a.repo or ("plan" if a.cmd == "flaky-tickets" else "code")
    if a.cmd == "flaky-tickets" and not a.tickets:
        ap.error("flaky-tickets needs --tickets")
    if a.send and request is None:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import dume_steps
        request = dume_steps.dume_request(a.requester, a.repo)
    return _flaky(a, request) if a.cmd == "flaky-tickets" else _shard_times(a, request, read_file, write_file)


if __name__ == "__main__":
    sys.exit(main())
