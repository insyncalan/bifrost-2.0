"""P5, Build: the entry check (Ready for Build -> Build), the five progress measures, the stop, and the exit check (Build -> QA). Scripts only: every answer is
computed from facts the caller gathered (the queue, the open PR diffs, git, the pre-CI record); nothing here is typed by a person and nothing asks a model.
This module decides and makes envelopes; it never writes the ledger (Dum-E does, bifrost/dume.py) and never touches GitHub (Dum-E cuts and deletes branches).
A fact that was not gathered (None) fails its check as "not checked": never a pass, never a guess.

Design: "Stage 1 Ready for Build -> 2 Build", "Build progress", "Stage 2 Build -> 3 QA". The engine rows are T05 to T13 of rules/transitions.json.
LIMITS: the entry check trusts the facts it is given (who gathers the open PR diffs and the queue is the caller's part); the tests-first proof and the count of named
tests passing are records made by the caller's runs, read here, not run here; the pre-CI record is read as <folder>/<head sha>.json holding head and result.
The measures read the branch in the clone they are given (the caller fetches first; a branch that is not there is logged "not checked", it is not "no movement").
lines_changed is the diff against the base, so lines a merge of main brought in are counted; the movement rule does not use it. The sweep's envelopes of one
hour are queued once: a second sweep of the same hour with other numbers has the same ids and the ledger refuses it. An entry check of the same ticket in the
same second has the same id. The number of named tests (the design says 10 to 15) is the Ready lint's part, not checked here."""
import json
import os
import re
import sqlite3
import subprocess
import sys

from . import sweep as _sweep

ENTRY = ("queue_order", "dependencies", "file_clash", "freshness", "one_owner", "hash_match")
EXIT = ("done_signal", "named_tests_in_change", "tests_first", "pre_ci_green", "scan_clean")
REASON = {"queue_order": "blocked", "dependencies": "blocked", "file_clash": "clash", "freshness": "stale", "one_owner": "blocked", "hash_match": "stale"}
FRESH_DAYS, DAY = 7, 86400
ROUND_KINDS = {"BUILD_EXIT_CHECKED": "fail", "PRE_CI_RECORDED": "fail", "QA_FAILED": None}     # kind -> the result that counts a round (None: the kind alone); a QA fail is a Build round too (design, stage 3; row T16 effect round 1)
RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rules", "qa.json")
CAP_NAMES = ("build", "read", "merge_refusals")
NOT_CHECKED = "not checked: "
SHA = re.compile(r"[0-9a-f]{40}\Z")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\Z")


def _sha(x):
    return isinstance(x, str) and bool(SHA.match(x))


def _ref(x):
    """A branch name or sha that came from a ticket or a ledger row, checked before git sees it: it never starts with "-" and holds no space."""
    if not isinstance(x, str) or not REF.match(x) or ".." in x:
        raise RuntimeError(f"not a branch name or sha: {str(x)[:40]!r}")
    return x


def _rank(t):
    """Queue order: priority (P0 first), then release (1.3 before 1.10), then the ticket number."""
    release = tuple(int(p) if p.isdigit() else 10 ** 6 for p in str(t.get("release") or "").split(".")) or (10 ** 6,)
    prio = str(t.get("priority") or "").lstrip("Pp")
    return (int(prio) if prio.isdigit() else 10 ** 6, release, int(t["id"]) if str(t["id"]).isdigit() else 10 ** 9)


MAX_OWNER = 200


def _name(o):
    """An owner as the event can keep it: text, no NUL, storable as UTF-8, not over MAX_OWNER characters (an empty one is allowed here and not counted)."""
    if not isinstance(o, str) or "\x00" in o or len(o) > MAX_OWNER:
        return False
    try:
        o.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def entry_check(f):
    """The six checks. -> {"result": "pass" | "fail", "reason": None | "stale" | "clash" | "blocked", "failing": [{"check", "why"}]}, and on a pass "owner".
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
    elif not t.get("files"):
        no("file_clash", NOT_CHECKED + "the ticket names no files", "blocked")
    else:
        mine = set(t.get("files") or [])
        clash = sorted({f"{o['ticket']}: {p}" for o in f["in_flight"] if str(o["ticket"]) != str(t["id"]) for p in set(o.get("files") or []) & mine})
        if clash:
            no("file_clash", "same files as a ticket in Build, QA or Ready to Merge: " + "; ".join(clash))
    if f.get("main_changed") is None or not isinstance(t.get("ready_since"), (int, float)) or t["ready_since"] > f["now"]:
        no("freshness", NOT_CHECKED + "main's changes or the ticket's age were not read (a Ready time ahead of now is not an age)", "blocked")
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
    claim = t.get("owners") or []
    if not isinstance(claim, list) or not all(_name(o) for o in claim):
        owners = []
        no("one_owner", "the claim's owners are not a list of names (text that can be stored, at most %d characters)" % MAX_OWNER)
    else:
        owners = sorted({o.strip() for o in claim} - {""})
        if len(owners) != 1:
            no("one_owner", f"the claim names {len(owners)} owners, it must name one")
    if not t.get("hash") or t.get("hash") != t.get("ready_hash"):
        no("hash_match", "the five-item section is not the one the Ready check recorded")
    bad.sort(key=lambda x: ENTRY.index(x["check"]))
    reasons = {x["reason"] for x in bad}
    reason = next((r for r in ("stale", "clash", "blocked") if r in reasons), None)
    got = {"result": "fail" if bad else "pass", "reason": reason, "failing": [{"check": x["check"], "why": x["why"]} for x in bad]}
    if not bad:
        got["owner"] = owners[0]                               # on a pass only: the claim's one owner as the claim spells it (outer spaces stripped, case kept)
    return got


def _env(ticket, sid, ts, body, **more):
    return dict({"ticket": str(ticket), "source": "build", "source_id": sid, "event": body, "actor": "engine", "role": "Engine", "ts": int(ts)}, **more)


def entry_envelopes(ticket, check, main_sha, ts):
    """-> the envelopes for Dum-E: the result, and on a pass the order to cut the branch row-<id> from the latest main."""
    body = {"kind": "BUILD_ENTRY_CHECKED", "result": check["result"], "failing": check["failing"]}
    if check["reason"]:
        body["reason"] = check["reason"]
    if check["result"] == "pass" and check.get("owner"):
        body["owner"] = check["owner"]                          # who builds it: the panel's source for the owner (P10)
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
    branch, base, since = _ref(branch), _ref(base), _ref(last_head or base)
    code, head = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", ok=(0, 1))
    if code:
        _git(repo, "rev-parse", "--git-dir")                           # not a repository at all is an error, not a missing branch
        # the branch is not in this clone (measure 1 says so): nothing else was measured, so the count of tests is None and the sweep logs "not checked"
        return {"branch_exists": False, "tests_passing": None, "commits": 0, "lines_changed": 0, "last_commit_ts": None, "head": None}
    # the builder's own commits: what a merge of main brought in is not movement
    commits = int(_git(repo, "rev-list", "--count", "--first-parent", "--no-merges", f"{since}..{head}")[1])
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
    branch = _ref(branch or f"row-{ticket}")
    head = _git(repo, "rev-parse", "--verify", f"refs/heads/{branch}")[1]
    os.makedirs(bundle_dir, exist_ok=True)
    path = os.path.join(os.path.abspath(bundle_dir), f"{branch}-{head[:8]}.bundle")
    _git(repo, "bundle", "create", path, branch)
    _git(repo, "bundle", "verify", path)
    return {"bundle": path, "branch": branch, "head": head, "delete_branch": True}


def carry_out(env, repo, bundle_dir):
    """What Dum-E does with a sweep envelope before writing it: a BUILD_STOPPED gets its bundle (made now) and the order to delete the branch.
    A bundle that cannot be made stops nothing: the answer is a SWEEP_NOT_CHECKED envelope with its own id, so the stop stays owed and the next sweep
    hands it over again; the other envelopes of the sweep are written all the same."""
    if env["event"].get("kind") != "BUILD_STOPPED":
        return env
    try:
        return dict(env, event=dict(env["event"], **stop_build(repo, env["ticket"], bundle_dir)))
    except Exception as e:
        return dict(env, source_id=env["source_id"] + ":no-bundle", result="not checked",
                    event={"kind": "SWEEP_NOT_CHECKED", "error": f"BUILD_STOPPED not carried out, no bundle: {type(e).__name__}: {str(e)[:200]}"})


def pre_ci_record(folder, head):
    """The pre-CI record of exactly this head (<folder>/<head>.json), or None: no record, unreadable, or one that names another head."""
    if not _sha(head):
        return None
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

    sig, known = f.get("ready_for_qa"), _sha(head)                      # no head is never a match: None equals None proves nothing
    if not known:
        no("done_signal", NOT_CHECKED + "the head is not a full sha")
    elif not sig:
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
    elif not _sha(f.get("base_sha")):
        no("tests_first", NOT_CHECKED + "the base sha is not known")
    elif run.get("sha") != f.get("base_sha"):
        no("tests_first", f"the proof ran on {str(run.get('sha'))[:8]}, not on the base {str(f.get('base_sha'))[:8]}")
    else:
        results = run.get("results") or {}
        passing = [t for t in named if results.get(t) == "pass"]
        unknown = [t for t in named if results.get(t) not in ("pass", "fail", "error")]      # an error on the base (the module is not there yet) is a test that does not pass there
        if passing:
            no("tests_first", "pass on the base already: " + ", ".join(passing))
        elif unknown:
            no("tests_first", NOT_CHECKED + "no result on the base for: " + ", ".join(unknown))
    rec = f.get("pre_ci")
    if not known:
        no("pre_ci_green", NOT_CHECKED + "the head is not a full sha")
    elif not rec:
        no("pre_ci_green", "no pre-CI record for this head")
    elif rec.get("head") != head:
        no("pre_ci_green", f"the pre-CI record is of {str(rec.get('head'))[:8]}, an other head")
    elif rec.get("result") != "pass":
        no("pre_ci_green", f"pre-CI on this head: {rec.get('result')}")
    scan = f.get("scan")
    if not known or not scan or scan.get("head") != head:
        no("scan_clean", NOT_CHECKED + "no scan result for this head")
    elif scan.get("result") != "clean":
        no("scan_clean", f"the scan: {scan.get('result')}")
    return {"result": "fail" if bad else "pass", "failing": bad}


def exit_envelope(ticket, check, head, ts):
    """-> the envelope for Dum-E. A fail sends the PR back to draft and counts one round (engine row T12); a pass moves the ticket to QA (T13)."""
    return _env(ticket, f"{ticket}:exit:{head}:{int(ts)}", ts, {"kind": "BUILD_EXIT_CHECKED", "result": check["result"], "failing": check["failing"]},
                head=head, result=check["result"])


def caps(path=None):
    """The loop caps from rules/qa.json (or `path`): {"build", "read", "merge_refusals"}, each a whole number of at least 1. Read on every call, so a change of
    the file is a change of the cap. A file that lacks one or holds another kind of value raises ValueError (no default is ever used). Only the Build cap is read
    by code today (round_limit). The READ cap 2 and the merge-refusal cap 2 are stored and validated in qa.json, but nothing reads them yet: no READ-round or
    merge-refusal counter exists, so the READ loop and the MERGE_ARGOS loop stay open for a later row."""
    with open(path or RULES, encoding="utf-8") as fh:
        got = json.load(fh).get("caps")
    if not isinstance(got, dict) or any(type(got.get(k)) is not int or got[k] < 1 for k in CAP_NAMES) or set(got) - set(CAP_NAMES):
        raise ValueError("qa rules: caps must hold build, read and merge_refusals, each a whole number of at least 1")
    return {k: got[k] for k in CAP_NAMES}


def round_limit(ticket, events, build, ts, rules=None):
    """`events`: the ticket's event bodies since its branch was cut, oldest first; `build`: what names this build of the ticket (the id or time of its
    BRANCH_CREATED). Three failed rounds (a failed pre-CI, a failed exit check) -> the BUILD_ROUND_LIMIT_HIT envelope for Jarvis and Wanda; fewer -> None.
    A failed QA (QA_FAILED) is a round too. The number of rounds is the Build cap of rules/qa.json (`rules`: another file, for tests), checked at the cap.
    This function only counts what it is given: the envelope comes when the next exit check fails (main() calls it then); a QA_FAILED event alone does not
    produce it in this module. One escalation per build: a fourth failure gives the same id, which the ledger takes once."""
    rounds = sum(1 for e in events if e.get("kind") in ROUND_KINDS and ROUND_KINDS[e["kind"]] in (None, e.get("result")))
    if rounds < caps(rules)["build"]:
        return None
    return _env(ticket, f"{ticket}:round-limit:{build}", ts, {"kind": "BUILD_ROUND_LIMIT_HIT", "rounds": rounds, "to": ["Jarvis", "Wanda"]})


def _rounds(ledger, ticket, env):
    """-> (the ticket's event bodies since its branch was cut, then what still waits in the outbox, then this one; what names this build). An event of the
    same id already there is not counted twice. LIMIT: what waits in the outbox is counted whatever build it is of."""
    eid = _dume().event_id(env)
    con = _sweep.open_read_only(ledger)
    try:
        cut = con.execute("SELECT id FROM event_log WHERE ticket = ? AND kind = 'BRANCH_CREATED' ORDER BY id DESC LIMIT 1", (ticket,)).fetchone()
        rows = con.execute("SELECT body FROM event_log WHERE ticket = ? AND id > ? AND event_id != ? ORDER BY id", (ticket, cut["id"] if cut else 0, eid)).fetchall()
        waits = con.execute("SELECT payload FROM outbox WHERE ticket = ? AND status = 'pending' AND idem_key != ? ORDER BY id", (ticket, eid)).fetchall()
    finally:
        con.close()
    return [json.loads(r["body"]) for r in rows] + [json.loads(r["payload"])["event"] for r in waits] + [env["event"]], cut["id"] if cut else 0


def _dume():
    from . import dume                                                 # here, not at the top: dume.py is the writer, this module only makes envelopes
    return dume


def main(argv=None):
    """python3 -m bifrost.build <ledger file> entry|exit <facts file> [--now SECONDS] [--pre-ci FOLDER] [--queue]: one check, from a JSON file of gathered facts
    (the keys entry_check and exit_check read; entry also needs main_sha, the latest main). Prints the envelopes for Dum-E, one a line. Exit 0 = passed,
    1 = refused (the envelope says why), 2 = it could not run. --pre-ci: the pre-CI record of exactly this head is read from that folder (exit only; it replaces a
    pre_ci in the file). A refused exit that is the third failed round of this build adds BUILD_ROUND_LIMIT_HIT, once per build (rounds in the ledger and
    rounds still waiting in the outbox both count). --queue: each envelope is put in the outbox of the ledger file, where `python3 -m bifrost.dume <ledger file>
    replay` takes it in; without it nothing is written. An envelope the outbox refuses (the same check of the same second with other facts) is exit 2 and
    nothing after it is queued. The time is --now, or the clock: a `now` in the facts file is not used."""
    import time
    try:
        plain, opts = _sweep.options(sys.argv[1:] if argv is None else argv, ("--now", "--pre-ci"))
        if len(plain) != 3 or plain[1] not in ("entry", "exit") or ("--pre-ci" in opts and plain[1] != "exit"):
            raise ValueError("usage: python3 -m bifrost.build <ledger file> entry|exit <facts file> [--now SECONDS] [--pre-ci FOLDER] [--queue]")
        ledger, what = plain[0], plain[1]
        if not os.path.isfile(ledger):
            raise ValueError(f"the ledger file {ledger} is not there")
        with open(plain[2], encoding="utf-8") as fh:
            f = json.load(fh)
        if not isinstance(f, dict):
            raise ValueError("the facts file must hold a JSON object")
        now = int(opts["--now"]) if "--now" in opts else int(time.time())
        if what == "entry":
            if not (isinstance(f.get("ticket"), dict) and f["ticket"].get("id")) or not _sha(f.get("main_sha")):
                raise ValueError("entry facts need ticket.id and main_sha (the full sha of the latest main)")
            check = entry_check(dict(f, now=now))
            envs = entry_envelopes(f["ticket"]["id"], check, f["main_sha"], now)
        else:
            if not (isinstance(f.get("ticket"), (str, int)) and not isinstance(f["ticket"], bool) and str(f["ticket"])) or not _sha(f.get("head")):
                raise ValueError("exit facts need ticket and head (the full sha the done signal names)")
            if "--pre-ci" in opts:
                f = dict(f, pre_ci=pre_ci_record(opts["--pre-ci"], f["head"]))
            check = exit_check(f)
            envs = [exit_envelope(f["ticket"], check, f["head"], now)]
            if check["result"] == "fail":
                events, cut = _rounds(ledger, str(f["ticket"]), envs[0])
                limit = round_limit(str(f["ticket"]), events, cut, now)
                envs += [limit] if limit and not any(e.get("kind") == "BUILD_ROUND_LIMIT_HIT" for e in events) else []
        for env in envs:
            if opts.get("--queue"):
                _sweep.queue(ledger, env, now)
            print(json.dumps(env, sort_keys=True, ensure_ascii=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return 0 if check["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
