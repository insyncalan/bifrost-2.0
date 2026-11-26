"""P5, Build: the entry check (Ready for Build -> Build), the five progress measures, the stop, and the exit check (Build -> QA). Scripts only: every answer is
computed from facts the caller gathered (the queue, the open PR diffs, git, the pre-CI record); nothing here is typed by a person and nothing asks a model.
This module decides and makes envelopes; it never writes the ledger (Dum-E does, bifrost/dume.py) and never touches GitHub (Dum-E cuts and deletes branches).
A fact that was not gathered (None) fails its check as "not checked": never a pass, never a guess.

Design: "Stage 1 Ready for Build -> 2 Build", "Build progress", "Stage 2 Build -> 3 QA". The engine rows are T05 to T13 of rules/transitions.json.
LIMITS: the entry check trusts the facts it is given (who gathers the open PR diffs and the queue is the caller's part); the tests-first proof and the count of named
tests passing are records made by the caller's runs, read here, not run here; the pre-CI record is read as <folder>/<head sha>.json holding head and result."""
import json
import os
import subprocess

from . import sweep as _sweep

ENTRY = ("queue_order", "dependencies", "file_clash", "freshness", "one_owner", "hash_match")
EXIT = ("done_signal", "named_tests_in_change", "tests_first", "pre_ci_green", "scan_clean")
REASON = {"queue_order": "blocked", "dependencies": "blocked", "file_clash": "clash", "freshness": "stale", "one_owner": "blocked", "hash_match": "stale"}
FRESH_DAYS, ROUNDS, DAY = 7, 3, 86400
ROUND_KINDS = ("BUILD_EXIT_CHECKED", "PRE_CI_RECORDED")
NOT_CHECKED = "not checked: "


def _rank(t):
    """Queue order: priority (P0 first), then release (1.3 before 1.10), then the ticket number."""
    release = tuple(int(p) if p.isdigit() else 10 ** 6 for p in str(t.get("release") or "").split(".")) or (10 ** 6,)
    return (str(t.get("priority") or "P9"), release, int(t["id"]) if str(t["id"]).isdigit() else 10 ** 9)


def entry_check(f):
    """The six checks. -> {"result": "pass" | "fail", "reason": None | "stale" | "clash" | "blocked", "failing": [{"check", "why"}]}.
    reason is what the engine acts on: stale -> Backlog, clash or blocked -> the ticket stays and the reason is logged."""
    t, bad = f["ticket"], []

    def no(check, why, reason=None):
        bad.append({"check": check, "why": why, "reason": reason or REASON[check]})

    queue = f.get("queue")
    if not queue:
        no("queue_order", NOT_CHECKED + "the queue was not read")
    else:
        top = min(queue, key=_rank)
        if str(top["id"]) != str(t["id"]):
            no("queue_order", f"the top of the queue is {top['id']}, not {t['id']}")
    if f.get("merged") is None:
        no("dependencies", NOT_CHECKED + "the merged tickets were not read")
    else:
        waits = [d for d in t.get("depends_on") or [] if str(d) not in {str(m) for m in f["merged"]}]
        if waits:
            no("dependencies", "not merged yet: " + ", ".join(map(str, waits)))
    if f.get("in_flight") is None:
        no("file_clash", NOT_CHECKED + "the files of the open PRs were not read", "blocked")
    else:
        mine = set(t.get("files") or [])
        clash = sorted({f"{o['ticket']}: {p}" for o in f["in_flight"] if str(o["ticket"]) != str(t["id"]) for p in set(o.get("files") or []) & mine})
        if clash:
            no("file_clash", "same files as a ticket in Build, QA or Ready to Merge: " + "; ".join(clash))
    if f.get("main_changed") is None or t.get("ready_since") is None:
        no("freshness", NOT_CHECKED + "main's changes or the ticket's age were not read", "blocked")
    else:
        why = []
        if f["now"] - t["ready_since"] > FRESH_DAYS * DAY:
            why.append(f"more than {FRESH_DAYS} days in Ready for Build")
        touched = sorted(set(t.get("files") or []) & set(f["main_changed"]))
        if touched:
            why.append("changed on main: " + ", ".join(touched))
        if why and f.get("lint") is None:
            no("freshness", NOT_CHECKED + "the Ready lint is due again (" + "; ".join(why) + ") and did not run", "blocked")
        elif why and f["lint"] is not True:
            no("freshness", "the Ready lint failed when run again (" + "; ".join(why) + ")")
    owners = t.get("owners") or []
    if len(owners) != 1:
        no("one_owner", f"the claim names {len(owners)} owners, it must name one")
    if not t.get("hash") or t.get("hash") != t.get("ready_hash"):
        no("hash_match", "the five-item section is not the one the Ready check recorded")
    bad.sort(key=lambda x: ENTRY.index(x["check"]))
    reasons = {x["reason"] for x in bad}
    reason = next((r for r in ("stale", "clash", "blocked") if r in reasons), None)
    return {"result": "fail" if bad else "pass", "reason": reason, "failing": [{"check": x["check"], "why": x["why"]} for x in bad]}


def _env(ticket, sid, ts, body, **more):
    return dict({"ticket": str(ticket), "source": "build", "source_id": sid, "event": body, "actor": "engine", "role": "Engine", "ts": int(ts)}, **more)


def entry_envelopes(ticket, check, main_sha, ts):
    """-> the envelopes for Dum-E: the result, and on a pass the order to cut the branch row-<id> from the latest main."""
    body = {"kind": "BUILD_ENTRY_CHECKED", "result": check["result"], "failing": check["failing"]}
    if check["reason"]:
        body["reason"] = check["reason"]
    out = [_env(ticket, f"{ticket}:entry:{int(ts)}", ts, body, result=check["result"])]
    if check["result"] == "pass":
        out.append(_env(ticket, f"{ticket}:branch:{int(ts)}", ts, {"kind": "BRANCH_ORDERED", "branch": f"row-{ticket}", "base": main_sha}))
    return out


def _git(repo, *args, ok=(0,)):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120)
    if p.returncode not in ok:
        raise RuntimeError(f"git {' '.join(args[:2])} failed ({p.returncode}): {p.stderr.strip()[:200]}")
    return p.returncode, p.stdout.strip()


def measures(repo, branch, base, tests_passing, last_head=None):
    """The five measures, by script: (1) the branch exists, (2) named tests passing (the caller's run), (3) commits since the last log, (4) lines changed against
    the base, (5) the time of the last commit. `head` is kept so the next log can count from it. A git that cannot answer raises: the sweep logs "not checked"."""
    code, head = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", ok=(0, 1))
    if code:
        _git(repo, "rev-parse", "--git-dir")                           # not a repository at all is an error, not a missing branch
        return {"branch_exists": False, "tests_passing": tests_passing, "commits": 0, "lines_changed": 0, "last_commit_ts": None, "head": None}
    commits = int(_git(repo, "rev-list", "--count", f"{last_head or base}..{head}")[1])
    stat = _git(repo, "diff", "--shortstat", f"{base}...{head}")[1]
    lines = sum(int(part.split()[0]) for part in stat.split(",") if "insertion" in part or "deletion" in part)
    return {"branch_exists": True, "tests_passing": tests_passing, "commits": commits, "lines_changed": lines,
            "last_commit_ts": int(_git(repo, "log", "-1", "--format=%ct", head)[1]), "head": head}


def progress_measure(repo, ledger, tests_passing):
    """-> the measure function the sweep calls. The base is the one BRANCH_CREATED recorded; commits count from the head of the last logged measure.
    `tests_passing(ticket)`: the count of named tests passing, from the caller's run (None = not run: the sweep then logs "not checked")."""
    def measure(ticket, name):
        if name != "build_progress":
            return None
        con = _sweep.open_read_only(ledger)
        try:
            cut = con.execute("SELECT id, body FROM event_log WHERE ticket = ? AND kind = 'BRANCH_CREATED' ORDER BY id DESC LIMIT 1", (ticket,)).fetchone()
            if cut is None:
                return None
            body = json.loads(cut["body"])
            last = con.execute("SELECT body FROM event_log WHERE ticket = ? AND kind = 'BUILD_PROGRESS_MEASURED' AND id > ? ORDER BY id DESC LIMIT 1",
                               (ticket, cut["id"])).fetchone()
        finally:
            con.close()
        last_head = ((json.loads(last["body"]).get("measures") or {}).get("head") if last else None)
        return measures(repo, body.get("branch") or f"row-{ticket}", body["base"], tests_passing(ticket), last_head=last_head)
    return measure


def stop_build(repo, ticket, bundle_dir, branch=None):
    """The stop, the part done on this box: the work is bundled for reference. -> {"bundle", "branch", "head", "delete_branch": True}.
    The branch itself is deleted by Dum-E on GitHub after this; a bundle that cannot be made or read back raises, and then nothing is deleted."""
    branch = branch or f"row-{ticket}"
    head = _git(repo, "rev-parse", "--verify", f"refs/heads/{branch}")[1]
    os.makedirs(bundle_dir, exist_ok=True)
    path = os.path.join(os.path.abspath(bundle_dir), f"{branch}-{head[:8]}.bundle")
    _git(repo, "bundle", "create", path, branch)
    _git(repo, "bundle", "verify", path)
    return {"bundle": path, "branch": branch, "head": head, "delete_branch": True}


def carry_out(env, repo, bundle_dir):
    """What Dum-E does with a sweep envelope before writing it: a BUILD_STOPPED gets its bundle (made now) and the order to delete the branch."""
    if env["event"].get("kind") != "BUILD_STOPPED":
        return env
    return dict(env, event=dict(env["event"], **stop_build(repo, env["ticket"], bundle_dir)))


def pre_ci_record(folder, head):
    """The pre-CI record of exactly this head (<folder>/<head>.json), or None: no record, unreadable, or one that names another head."""
    try:
        with open(os.path.join(folder, f"{head}.json"), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("head") == head else None


def exit_check(f):
    """The five checks on the head the done signal names. -> {"result": "pass" | "fail", "failing": [{"check", "why"}]}."""
    head, bad = f["head"], []

    def no(check, why):
        bad.append({"check": check, "why": why})

    sig = f.get("ready_for_qa")
    if not sig:
        no("done_signal", "the PR is not marked Ready for QA")
    elif sig.get("head") != head:
        no("done_signal", f"Ready for QA was given on {str(sig.get('head'))[:8]}, not on this head")
    elif not sig.get("pr") or str(sig.get("ticket")) != str(f["ticket"]):
        no("done_signal", "the PR is not linked to the ticket")
    named = f.get("named_tests") or []
    if not named:
        no("named_tests_in_change", NOT_CHECKED + "the ticket's named tests were not read")
    else:
        gone = [t for t in named if t not in set(f.get("tests_in_change") or [])]
        if gone:
            no("named_tests_in_change", "not in the change: " + ", ".join(gone))
    run = f.get("base_run")
    if not run or not named:
        no("tests_first", NOT_CHECKED + "the named tests were not run on the base sha")
    elif run.get("sha") != f.get("base_sha"):
        no("tests_first", f"the proof ran on {str(run.get('sha'))[:8]}, not on the base {str(f.get('base_sha'))[:8]}")
    else:
        results = run.get("results") or {}
        passing = [t for t in named if results.get(t) == "pass"]
        unknown = [t for t in named if results.get(t) not in ("pass", "fail")]
        if passing:
            no("tests_first", "pass on the base already: " + ", ".join(passing))
        elif unknown:
            no("tests_first", NOT_CHECKED + "no result on the base for: " + ", ".join(unknown))
    rec = f.get("pre_ci")
    if not rec:
        no("pre_ci_green", "no pre-CI record for this head")
    elif rec.get("head") != head:
        no("pre_ci_green", f"the pre-CI record is of {str(rec.get('head'))[:8]}, an other head")
    elif rec.get("result") != "pass":
        no("pre_ci_green", f"pre-CI on this head: {rec.get('result')}")
    scan = f.get("scan")
    if not scan or scan.get("head") != head:
        no("scan_clean", NOT_CHECKED + "no scan result for this head")
    elif scan.get("result") != "clean":
        no("scan_clean", f"the scan: {scan.get('result')}")
    return {"result": "fail" if bad else "pass", "failing": bad}


def exit_envelope(ticket, check, head, ts):
    """-> the envelope for Dum-E. A fail sends the PR back to draft and counts one round (engine row T12); a pass moves the ticket to QA (T13)."""
    return _env(ticket, f"{ticket}:exit:{head}:{int(ts)}", ts, {"kind": "BUILD_EXIT_CHECKED", "result": check["result"], "failing": check["failing"]},
                head=head, result=check["result"])


def round_limit(ticket, events, ts):
    """`events`: the ticket's event bodies since its branch was cut, oldest first. Three failed rounds (a failed pre-CI, a failed exit check) -> the
    BUILD_ROUND_LIMIT_HIT envelope for Jarvis and Wanda; fewer -> None."""
    rounds = sum(1 for e in events if e.get("kind") in ROUND_KINDS and e.get("result") == "fail")
    if rounds < ROUNDS:
        return None
    return _env(ticket, f"{ticket}:round-limit:{rounds}", ts, {"kind": "BUILD_ROUND_LIMIT_HIT", "rounds": rounds, "to": ["Jarvis", "Wanda"]})
