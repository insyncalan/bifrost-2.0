"""P6, QA: script-decided QA on one head. Computed size and risk at QA entry (RISK_RAISED when higher than the ticket declared), which checks the ticket needs,
the results kept per head with the newest run winning, a computed merge of main (CI again, the read stands), and the verdict (QA_PASSED only when every blocking
result is on the same head). Scripts only: nothing here asks a model and nothing is typed by a person. This module decides and makes envelopes; it never writes
the ledger (Dum-E does) and starts no check itself (the caller starts what the QA_CHECK_STARTED envelopes name).

Design: "Stage 3: QA". Engine rows T15 (RISK_RAISED), T16 (QA_FAILED), T17 (QA_PASSED), T18 (HEAD_CHANGED). The numbers and path lists are in rules/qa.json.
LIMITS: the size bands (at most 399, at most 800 changed lines) and the path rules were ruled by the Head on 27-11 and are kept in the rules file; a result is a
QA_CHECK_RESULT body (check, head, result, run_id, finished_at), so the caller maps the collector's CI_RESULT lines to the check "ci" or "mac"; the read, the
by-eye, test-honesty and scope are run by others (P12, a fresh reader), only their result lines are read here."""
import json
import os
import re
from datetime import datetime

from . import build as _build

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rules", "qa.json")
RESULT_KINDS = ("QA_CHECK_RESULT",)
DECIDED = ("pass", "fail")
ALWAYS = ("test_honesty", "scope", "ci")                               # these block every ticket; no list a caller hands in can leave one out
SAID = ("read", "by_eye")                                              # these depend on the ticket: the caller says true or false, never leaves one out


def _checked(rules):
    if not isinstance(rules.get("blocking"), list) or set(ALWAYS + SAID) - set(rules["blocking"]) or not isinstance(rules.get("never_blocks"), dict):
        raise ValueError("qa rules: blocking must list " + ", ".join(ALWAYS + SAID) + ", and never_blocks must be there")
    return rules


def load(path=None):
    with open(path or RULES, encoding="utf-8") as f:
        rules = json.load(f)
    bands = rules["size"]
    if not (isinstance(bands.get("S"), int) and isinstance(bands.get("M"), int) and 0 < bands["S"] < bands["M"]):
        raise ValueError("qa rules: size bands must be whole numbers with S under M")
    if set(rules["risk_paths"]) != set(rules["risks"]) - {"none"} or rules["risks"][0] != "none" or rules["sizes"] != ["S", "M", "L"]:
        raise ValueError("qa rules: every risk but none needs its path rule, and no other risk has one")
    for kind, how in rules["risk_paths"].items():
        words = [w for key in ("extensions", "tokens") for w in how.get(key) or []]
        if set(how) - {"extensions", "tokens"} or not words or any(not isinstance(w, str) or not re.fullmatch(r"[a-z0-9]+", w) for w in words):
            raise ValueError(f"qa rules: the path rule of {kind} must list extensions or tokens, lower-case words")
    return _checked(rules)


def computed(lines, paths, rules=None):
    """Size from the changed lines, risk from the paths touched. -> {"size", "lines", "risk": [kinds, empty = none]}."""
    rules = rules or load()
    if not isinstance(lines, int) or isinstance(lines, bool) or lines < 0 or paths is None:
        raise ValueError("not checked: the changed lines or the paths were not read")
    size = "S" if lines <= rules["size"]["S"] else "M" if lines <= rules["size"]["M"] else "L"
    risk = set()
    for p in paths:
        tokens = [t for t in re.split(r"[/._-]", str(p).lower()) if t]      # whole parts of the path: feedback.py is not "db", author.md is not "auth"
        for kind, how in rules["risk_paths"].items():
            if (tokens and "." in str(p) and tokens[-1] in (how.get("extensions") or [])) or set(tokens) & set(how.get("tokens") or []):
                risk.add(kind)
    risk = sorted(risk)
    return {"size": size, "lines": lines, "risk": risk}


def computed_from_git(repo, base, head, rules=None):
    """The same, measured: `git diff --shortstat` and the names of the changed files, base...head."""
    base, head = _build._ref(base), _build._ref(head)
    stat = _build._git(repo, "diff", "--shortstat", f"{base}...{head}")[1]
    lines = sum(int(part.split()[0]) for part in stat.split(",") if "insertion" in part or "deletion" in part)
    names = _build._git(repo, "diff", "--name-only", f"{base}...{head}")[1]
    return computed(lines, [n for n in names.splitlines() if n], rules)


def _env(ticket, sid, ts, body, head, **more):
    return dict({"ticket": str(ticket), "source": "qa", "source_id": sid, "event": body, "head": head, "actor": "engine", "role": "Engine", "ts": int(ts)}, **more)


def entry(ticket, declared, comp, head, ts, rules=None):
    """QA entry. `declared`: the ticket's {"size", "risk"}; `comp`: computed(). The rules use the higher of declared and computed.
    -> {"size", "risk", "raised", "required": {check: bool}, "envelopes": [RISK_RAISED when raised, then one QA_CHECK_STARTED per check to start, all on head]}."""
    rules = rules or load()
    sizes = rules["sizes"]
    if declared.get("size") not in sizes or declared.get("risk") not in rules["risks"]:
        raise ValueError(f"the ticket declares no size or risk from the lists: {declared.get('size')!r}, {declared.get('risk')!r}")
    if not _build._sha(head):
        raise ValueError("the head is not a full sha")
    said = [] if declared["risk"] == "none" else [declared["risk"]]
    size = max(declared["size"], comp["size"], key=sizes.index)
    risk = sorted(set(said) | set(comp["risk"]))
    raised = sizes.index(comp["size"]) > sizes.index(declared["size"]) or bool(set(comp["risk"]) - set(said))
    required = {"test_honesty": True, "scope": True, "ci": True,
                "read": raised or size != "S" or bool(risk),
                "by_eye": raised or "visible UI" in risk}
    out = []
    if raised:
        out.append(_env(ticket, f"{ticket}:risk:{head}", ts, {"kind": "RISK_RAISED", "declared": dict(declared), "computed": comp, "size": size, "risk": risk}, head))
    for check in [c for c in rules["blocking"] if required[c]] + sorted(rules["never_blocks"]):
        out.append(_env(ticket, f"{ticket}:start:{check}:{head}", ts, {"kind": "QA_CHECK_STARTED", "check": check, "blocking": check in required}, head))
    return {"size": size, "risk": risk, "raised": raised, "required": required, "envelopes": out}


def read_scope(prior_read_head, new_head, is_ancestor, *, base):
    """Delta read on new commits (P6-05). What the read looks at when the head moved. `prior_read_head`: the head of the last recorded read, or None;
    `new_head`: the head now; `is_ancestor(a, b) -> bool`: supplied by the caller (this function runs no git); `base`: the branch base sha (keyword only).
    -> None when nothing is to be read (the prior read is of this very head); (prior_read_head, new_head) when the prior read is an ancestor of the new head
    (only the new commits); else (base, new_head), the full range (no prior read, or a rebase or force push made the prior read no ancestor).
    Raises ValueError for a new head or a prior read head that is not a full sha. `base` is checked only on the full-range path: on the delta path (the prior read is
    an ancestor) it is not looked at, so a bad base gives no error there. is_ancestor is asked only when there is a prior read of another head."""
    if not _build._sha(new_head):
        raise ValueError("the new head is not a full sha")
    if prior_read_head is not None and not _build._sha(prior_read_head):
        raise ValueError("the prior read head is not a full sha")
    if prior_read_head == new_head:
        return None
    if prior_read_head is not None and is_ancestor(prior_read_head, new_head):
        return (prior_read_head, new_head)
    if not _build._sha(base):
        raise ValueError("the base is not a full sha")
    return (base, new_head)


def _when(rec):
    at = rec.get("finished_at")
    try:
        at = datetime.fromisoformat(at).timestamp() if isinstance(at, str) else float(at)
    except (TypeError, ValueError):
        at = float("-inf")                                             # a line with no finish time never beats one that has it
    if at != at:
        at = float("-inf")                                             # a time that is not a number compares false with everything: it would lock the line in
    run = rec.get("run_id")
    try:
        run = -1 if isinstance(run, bool) else int(run)                # "10" is run 10, newer than "9"
    except (TypeError, ValueError):
        run = -1
    return (at, run, 1 if rec.get("result") == "fail" else 0)          # same time, same run: the fail counts, whichever line came first


def results(events):
    """`events`: the ticket's event bodies in ledger order. -> {head: {check: the result line that counts}}.
    Per head and check the newest run wins (finish time, then run id), whatever order the lines arrived in; "not checked" (a cancelled or errored run) never
    replaces a pass or a fail. HEAD_CHANGED with merge_of_main true carries an APPROVE of the old head to the new one; a failed read and every other check are
    not carried. The caller sets merge_of_main only after is_merge_of_main() said so."""
    out, per = {}, {}                                                  # per: (head, check) -> {the check run's name: its line that counts}
    for e in events:
        if not isinstance(e, dict):
            continue
        kind = e.get("kind")
        if kind == "HEAD_CHANGED":
            new, old = e.get("head"), e.get("from")
            read = out.get(old, {}).get("read")
            if e.get("merge_of_main") is True and _build._sha(new) and read and read.get("result") == "pass" \
                    and out.get(new, {}).get("read", {}).get("result") not in DECIDED:
                out.setdefault(new, {})["read"] = dict(read, head=new, carried_from=read.get("carried_from") or old)
                per[(new, "read")] = {None: out[new]["read"]}
            continue
        if kind not in RESULT_KINDS or not _build._sha(e.get("head")) or not e.get("check"):
            continue
        names = per.setdefault((e["head"], e["check"]), {})
        key = e.get("name") if isinstance(e.get("name"), str) else None
        cur = names.get(key)
        if cur is None or (e.get("result") in DECIDED and (cur.get("result") not in DECIDED or _when(e) > _when(cur))) \
                or (e.get("result") not in DECIDED and cur.get("result") not in DECIDED and _when(e) > _when(cur)):
            names[key] = dict(e)
            out.setdefault(e["head"], {})[e["check"]] = _of_all(names)
    return out


def _of_all(names):
    """One QA check can be several check runs of a head (the Mac shards: each line carries its run's `name`). The check's line is the newest fail when one
    of them failed, else the newest that is not decided, else the newest pass: a pass of one never hides the fail of another."""
    lines = list(names.values())
    for pick in (lambda x: x.get("result") == "fail", lambda x: x.get("result") not in DECIDED):
        some = [x for x in lines if pick(x)]
        if some and len(lines) > 1:
            return max(some, key=_when)
    return max(lines, key=_when) if len(lines) > 1 else lines[0]


def is_merge_of_main(repo, old_head, new_head, main):
    """True only when new_head is exactly what git computes for "merge main into old_head": two parents, the first is old_head, the second is on main, and the
    tree is the computed merge tree (nothing added by hand). Any git error raises: the caller records "not checked" and every check runs again."""
    old_head, new_head, main = _build._ref(old_head), _build._ref(new_head), _build._ref(main)
    parents = _build._git(repo, "rev-list", "--parents", "-n", "1", new_head)[1].split()[1:]
    if len(parents) != 2 or parents[0] != _build._git(repo, "rev-parse", old_head)[1]:
        return False
    if _build._git(repo, "merge-base", "--is-ancestor", parents[1], main, ok=(0, 1))[0]:
        return False
    code, tree = _build._git(repo, "merge-tree", "--write-tree", parents[0], parents[1], ok=(0, 1))
    return code == 0 and tree.splitlines()[0] == _build._git(repo, "rev-parse", f"{new_head}^{{tree}}")[1]


def verdict(ticket, required, res, head, ts, rules=None):
    """-> the QA_FAILED envelope when a blocking check failed on this head; the QA_PASSED envelope when every blocking check that is required has a pass on this
    exact head; None while one is still owed. An extra file named by the scope script makes the read required. A Mac result never blocks: a fail or no result is
    listed for filing (Tech Debt - Priority, ledger release none)."""
    rules = _checked(rules or load())
    if any(not isinstance(required.get(c), bool) for c in SAID):
        raise ValueError("the required list must say read and by_eye, true or false")
    if not _build._sha(head):
        return None
    mine = res.get(head) or {}
    need = dict(required, **{c: True for c in ALWAYS})
    scope = mine.get("scope") or {}
    if scope.get("extra_files") or scope.get("extra"):                 # `extra` is the scope script's own key: a line that kept it must not hide the extras
        need["read"] = True
    blocking = [c for c in rules["blocking"] if need.get(c)]
    failed = [c for c in blocking if (mine.get(c) or {}).get("result") == "fail"]
    if failed:
        return _env(ticket, f"{ticket}:qa-failed:{head}", ts, {"kind": "QA_FAILED", "failed": failed, "checks": {c: (mine.get(c) or {}).get("result") or "not checked" for c in blocking}}, head, result="fail")
    if any((mine.get(c) or {}).get("result") != "pass" for c in blocking):
        return None
    debt = [dict({"check": c, "result": (mine.get(c) or {}).get("result") or "not run"}, **filing) for c, filing in sorted(rules["never_blocks"].items())
            if (mine.get(c) or {}).get("result") != "pass"]
    return _env(ticket, f"{ticket}:qa-passed:{head}", ts, {"kind": "QA_PASSED", "checks": {c: mine[c].get("run_id") for c in blocking}, "tech_debt": debt}, head, result="pass")


def _started(con, ticket, head):
    """What the QA entry of this head said is required, from the check starts the ledger holds or that still wait in its outbox (an entry queued a moment
    ago counts). None: there is no QA entry of this head."""
    bodies = [json.loads(r["body"]) for r in con.execute("SELECT body FROM event_log WHERE ticket = ? AND kind = 'QA_CHECK_STARTED' AND head = ? ORDER BY id", (ticket, head))]
    waits = [json.loads(r["payload"]) for r in con.execute("SELECT payload FROM outbox WHERE ticket = ? AND status = 'pending' ORDER BY id", (ticket,))]
    bodies += [w["event"] for w in waits if w.get("head") == head and w["event"].get("kind") == "QA_CHECK_STARTED"]
    blocking = {b.get("check") for b in bodies if b.get("blocking") is True}
    return {c: c in blocking for c in SAID} if bodies else None


def _decided(con, ticket, head):
    """The verdict this head already has, in the ledger or still waiting in its outbox: "QA_PASSED", "QA_FAILED" or None. A head has one verdict."""
    row = con.execute("SELECT kind FROM event_log WHERE ticket = ? AND kind IN ('QA_PASSED', 'QA_FAILED') AND head = ? ORDER BY id LIMIT 1", (ticket, head)).fetchone()
    if row:
        return row["kind"]
    for r in con.execute("SELECT payload FROM outbox WHERE ticket = ? AND status = 'pending' ORDER BY id", (ticket,)):
        w = json.loads(r["payload"])
        if w.get("head") == head and w["event"].get("kind") in ("QA_PASSED", "QA_FAILED"):
            return w["event"]["kind"]
    return None


def ci_result(fact, rules=None):
    """One line of the collector (bifrost/collector.py, a finished check run) -> the QA_CHECK_RESULT envelope of its check, or None: not a CI line, a check
    run no rule names (rules ci_checks), no ticket, no full head, or no run id or finish time. The envelope's time is the run's finish time and its id is
    the run's, so the same line given again is the same envelope."""
    rules = rules or load()
    if not isinstance(rules.get("ci_checks"), dict):
        raise ValueError("the QA rules name no ci_checks: no CI line can be read")
    ticket = fact.get("ticket") if isinstance(fact, dict) else None
    if not isinstance(fact, dict) or fact.get("name") != "CI_RESULT" or not _build._sha(fact.get("head_sha")) \
            or not isinstance(ticket, (str, int)) or isinstance(ticket, bool) or not str(ticket).strip():
        return None
    name, run = fact.get("check"), fact.get("run_id")
    check = next((c for c, how in sorted((rules.get("ci_checks") or {}).items())
                  if isinstance(name, str) and (name in (how.get("names") or []) or any(x and name.startswith(x) for x in how.get("prefixes") or []))), None)
    try:
        ts = int(datetime.fromisoformat(fact.get("finished_at")).timestamp())
    except (TypeError, ValueError):
        return None
    if check is None or not isinstance(run, int) or isinstance(run, bool) or ts <= 0:
        return None
    ticket, head = str(fact["ticket"]), fact["head_sha"]
    body = {"kind": "QA_CHECK_RESULT", "check": check, "head": head, "result": fact.get("result") if fact.get("result") in DECIDED else "not checked", "run_id": run,
            "finished_at": fact["finished_at"], "name": name, "evidence": fact.get("evidence")}
    return _env(ticket, f"{ticket}:result:{check}:{run}", ts, body, head, role="CI")


class LineRefused(ValueError):
    """A ready-made result line the reader will not take in."""


def ready_result(line, rules=None):
    """One READY-MADE line (a QA_CHECK_RESULT envelope that bifrost.qa_checks wrote for a script check) -> the envelope, rebuilt from its own facts, or LineRefused.
    Only the script checks may arrive this way (ALWAYS minus the rules' ci_checks: scope and test_honesty); a line can never claim ci, mac, read, by_eye or an
    unknown check, so no pass of those can be forged. The ticket, head (full sha), run id and finish time must be there and the source_id must be exactly
    <ticket>:result:<check>:<run_id>; a result that is not pass or fail is "not checked", as ci_result does."""
    rules = rules or load()
    script = sorted(set(ALWAYS) - set(rules.get("ci_checks") or {}))
    if not isinstance(line, dict):
        raise LineRefused("not queued: a result line must be a JSON object")
    ev, ticket = line.get("event"), line.get("ticket")
    if not isinstance(ev, dict) or ev.get("kind") != "QA_CHECK_RESULT":
        raise LineRefused("not queued: the line's event is not a QA_CHECK_RESULT")
    check, head, run = ev.get("check"), ev.get("head"), ev.get("run_id")
    if check not in script:
        raise LineRefused(f"not queued: a ready-made line may claim only {', '.join(script)}, not {str(check)[:40]!r}")
    if not _build._sha(head) or line.get("head") != head:
        raise LineRefused("not queued: the line's head is not a full sha, or the line and its event name different heads")
    if not isinstance(ticket, (str, int)) or isinstance(ticket, bool) or not str(ticket).strip():
        raise LineRefused("not queued: the line names no ticket")
    if not isinstance(run, int) or isinstance(run, bool) or line.get("source_id") != f"{ticket}:result:{check}:{run}":
        raise LineRefused("not queued: the source_id is not <ticket>:result:<check>:<run_id>")
    try:
        ts = int(datetime.fromisoformat(ev.get("finished_at")).timestamp())
    except (TypeError, ValueError):
        raise LineRefused("not queued: the line has no readable finished_at") from None
    if ts <= 0:
        raise LineRefused("not queued: the line has no readable finished_at")
    body = dict(ev, result=ev.get("result") if ev.get("result") in DECIDED else "not checked")
    return _env(str(ticket), line["source_id"], ts, body, head)       # role Engine, as every other qa envelope: the ledger has no role "QA"


def orders(ledger, folder, now, rules=None):
    """The checks a QA entry started and a work order starts (rules "ordered": not ci, not mac) -> one order file each, <folder>/<check>/<ticket>-<head>.json,
    written once. Not ordered: a check that has its pass or fail on the head, a head that has its verdict or was replaced (HEAD_CHANGED), an order already there, and an order its runner
    took (moved to <folder>/<check>/taken/). Reads the ledger, writes only the folder. -> the orders written now."""
    rules = rules or load()
    con = _sweep_module().open_read_only(ledger)
    try:
        rows = con.execute("SELECT ticket, head, body FROM event_log WHERE kind = 'QA_CHECK_STARTED' ORDER BY id").fetchall()
        made, res = [], {}
        for r in rows:
            body, ticket, head = json.loads(r["body"]), r["ticket"], r["head"]
            check = body.get("check")
            if check not in (rules.get("ordered") or []) or not _build._sha(head) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", ticket):
                continue
            to = os.path.join(folder, check, f"{ticket}-{head}.json")
            if os.path.exists(to) or os.path.exists(os.path.join(folder, check, "taken", os.path.basename(to))):
                continue
            if ticket not in res:
                events = [json.loads(x["body"]) for x in con.execute("SELECT body FROM event_log WHERE ticket = ? ORDER BY id", (ticket,))]
                res[ticket] = (results(events), {e.get("from") for e in events if e.get("kind") == "HEAD_CHANGED"})
            if ((res[ticket][0].get(head) or {}).get(check) or {}).get("result") in DECIDED or head in res[ticket][1] or _decided(con, ticket, head):
                continue
            order = {"ticket": ticket, "head": head, "check": check, "blocking": body.get("blocking") is True, "ordered_at": int(now)}
            os.makedirs(os.path.dirname(to), exist_ok=True)
            part = f"{to}.{os.getpid()}.part"
            with open(part, "w", encoding="utf-8") as fh:
                json.dump(order, fh, sort_keys=True)
            os.replace(part, to)
            made.append(order)
    finally:
        con.close()
    return made


def _sweep_module():
    from . import sweep
    return sweep


def main(argv=None):
    """python3 -m bifrost.qa <ledger file> entry <facts file> --repo CLONE [--now SECONDS] [--queue]
       python3 -m bifrost.qa <ledger file> verdict <facts file> [--now SECONDS] [--queue]
       python3 -m bifrost.qa <ledger file> results <lines file> [--now SECONDS] [--queue]
       python3 -m bifrost.qa <ledger file> starts --orders FOLDER [--now SECONDS]
    results: the file is a JSON list of lines: a collector line of a check the rules name becomes its QA_CHECK_RESULT (ci_result); a ready-made
      QA_CHECK_RESULT envelope of a script check (scope, test_honesty) is taken in as it is (ready_result); a line that is not an object, or an envelope that claims
      another kind or check (ci, mac, read, by_eye), has no full head, no ticket, a source_id other than <ticket>:result:<check>:<run_id> or no finish time is
      refused like a line the outbox refuses (stderr, exit 1). Exit 0;
      1 = taken, but a line was not queued and is said on stderr (the outbox refused it: the same run given before with other content; or it finished
      more than 10 minutes after now: the ledger refuses an order dated ahead); the lines after it are still queued; 2 = it could not run.
    starts: writes the work orders of the started checks to the folder (orders), prints each order written, never writes the ledger. Exit 0, or 2.
    entry and verdict: one QA step from a JSON file of facts. Prints the envelopes for Dum-E, one a line. --queue: each is put in the outbox of the ledger file, where
    `python3 -m bifrost.dume <ledger file> replay` takes it in; without it nothing is written.
    entry: facts ticket, head, base_sha, declared {"size", "risk"}; the size and risk are measured from the clone (base_sha...head; the caller fetches first).
      Exit 0, or 2 when it could not run.
      A head that was entered before (its check starts are in the ledger or wait in the outbox) is not entered again: exit 0, nothing printed or queued.
    verdict: facts ticket, head. What is required is what the QA entry of this head started (the QA_CHECK_STARTED lines in the ledger or still waiting in
      its outbox); a facts file cannot say it ("required" in the facts is refused). The results are the ticket's lines in the ledger, not what still
      waits in a queue. Exit 0 = QA_PASSED, 1 = QA_FAILED, 3 = a blocking result is still owed (nothing printed, nothing queued), 2 = it could not run.
      A head has one verdict: asked again, the exit is that verdict's and nothing is printed or queued (a pass after QA_FAILED needs a new head)."""
    import sys
    import time
    from . import sweep as _sweep
    usage = ("usage: python3 -m bifrost.qa <ledger file> entry <facts file> --repo CLONE | verdict <facts file> | results <lines file> | starts --orders FOLDER"
             "  [--now SECONDS] [--queue]")
    try:
        plain, opts = _sweep.options(sys.argv[1:] if argv is None else argv, ("--now", "--repo", "--orders"))
        what = plain[1] if len(plain) > 1 else None
        if what not in ("entry", "verdict", "results", "starts") or len(plain) != (2 if what == "starts" else 3) or ("--repo" in opts) != (what == "entry") \
                or ("--orders" in opts) != (what == "starts") or (what == "starts" and opts.get("--queue")):
            raise ValueError(usage)
        ledger = plain[0]
        if not os.path.isfile(ledger):
            raise ValueError(f"the ledger file {ledger} is not there")
        now = int(opts["--now"]) if "--now" in opts else int(time.time())
        if what == "starts":
            for order in orders(ledger, opts["--orders"], now):
                print(json.dumps(order, sort_keys=True, ensure_ascii=False))
            return 0
        with open(plain[2], encoding="utf-8") as fh:
            f = json.load(fh)
        if what == "results":
            if not isinstance(f, list):
                raise ValueError("the lines file must hold a JSON list of the collector's lines")
            refused = 0
            for line in f:
                try:
                    env = ready_result(line) if not isinstance(line, dict) or "event" in line else ci_result(line)
                    if not env:
                        continue
                    if env["ts"] > now + 600:
                        raise ValueError(f"not queued: {env['source_id'][:120]} finished after now")
                    if opts.get("--queue"):
                        _sweep.queue(ledger, env, now)
                except ValueError as e:
                    refused += 1
                    print(str(e)[:300], file=sys.stderr)
                    continue
                print(json.dumps(env, sort_keys=True, ensure_ascii=False))
            return 1 if refused else 0
        if not isinstance(f, dict):
            raise ValueError("the facts file must hold a JSON object")
        ticket = f.get("ticket")
        if not (isinstance(ticket, (str, int)) and not isinstance(ticket, bool) and str(ticket)) or not _build._sha(f.get("head")):
            raise ValueError("the facts need ticket and head (a full sha)")
        ticket, head = str(ticket), f["head"]
        if what == "entry":
            if not _build._sha(f.get("base_sha")) or not isinstance(f.get("declared"), dict):
                raise ValueError("entry facts need base_sha (a full sha) and declared {size, risk}")
            con = _sweep.open_read_only(ledger)
            try:
                entered = _started(con, ticket, head) is not None
            finally:
                con.close()
            if entered:
                return 0
            envs = entry(ticket, f["declared"], computed_from_git(opts["--repo"], f["base_sha"], head), head, now)["envelopes"]
        else:
            if "required" in f:
                raise ValueError("what is required comes from the QA entry of the head, not from the facts file: take \"required\" out")
            con = _sweep.open_read_only(ledger)
            try:
                required, decided = _started(con, ticket, head), _decided(con, ticket, head)
                events = [json.loads(r["body"]) for r in con.execute("SELECT body FROM event_log WHERE ticket = ? ORDER BY id", (ticket,))]
            finally:
                con.close()
            if decided:
                return 0 if decided == "QA_PASSED" else 1
            if required is None:
                raise ValueError(f"the ledger holds no QA entry of head {head[:8]} for ticket {ticket[:40]}")
            env = verdict(ticket, required, results(events), head, now)
            if env is None:
                return 3
            envs = [env]
        for env in envs:
            if opts.get("--queue"):
                _sweep.queue(ledger, env, now)
            print(json.dumps(env, sort_keys=True, ensure_ascii=False))
    except Exception as e:                                             # whatever stopped it (a git that did not answer too): it could not run, never "failed QA"
        print(f"{type(e).__name__}: {e}"[:500], file=sys.stderr)
        return 2
    return 1 if what == "verdict" and envs[0]["event"]["kind"] == "QA_FAILED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
