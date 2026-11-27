"""P3 clock: the one command a clock starts every hour. It starts nothing itself: no process, no network; each step is a function of this package.

  python3 -m bifrost.tick <ledger file> --repo CLONE --bundles FOLDER [--tests FILE] [--facts FOLDER [--pre-ci FOLDER]] [--orders FOLDER] [--feeds FOLDER] [--now SECONDS]

The steps, in this order, each said in the one JSON line the tick prints ({"now", "time_dubai", "exit", "steps": [{"step", "exit", ...}]}):
  1 take in     what waits in the inbox and the outbox is taken in by Dum-E (dume.Gateway.replay).
  2 build       each <facts>/entry/*.json and <facts>/exit/*.json is checked once (bifrost.build, queued for Dum-E) and moved to <facts>/done/. A file
                that could not be checked stays where it is and is tried at the next tick.
  2b qa         when <facts>/qa-entry or <facts>/qa-verdict is there: each file through bifrost.qa, queued, moved to <facts>/done/. A verdict that is
                still owed a result stays in its folder and is asked again at the next tick (that is no failure; the step names the files that wait).
                When <facts>/qa-results is there, before it: each file (a JSON list of the collector's lines) through bifrost.qa results, then a take-in.
  3 sweep       the hourly sweep with the Build measures from the clone (bifrost.sweep --queue): a stop makes its bundle in --bundles first.
  4 take in     what steps 2 and 3 queued.
  4b qa orders  with --orders FOLDER: the work orders of the checks the QA entries started (bifrost.qa starts).
  5 retro feed  the feed of the day that closed at the latest 04:00 Dubai is written to <feeds>/retro-<date of that 04:00>.jsonl, when it is not there.
Exit 0, or 2 when a step could not run (the step says why; the steps after it still run). A check that refuses a build (bifrost.build exit 1) is a result.

LIMITS: the caller fetches the clone and gathers the facts files and the tests file first; nothing here reads GitHub. One tick at a time is the caller's
part (flock in the clock's line: docs/p3-clock/install.md). The ledger decides with the gateway's default. An escalation dated before a 04:00 but taken in
after that day's feed was written is not in the feed. A feed is written for the latest 04:00 only: a day the clock missed whole has no feed. A facts
file that can never be checked stays in its folder and the tick is exit 2 every hour until someone takes the file away."""
import contextlib
import datetime
import io
import json
import os
import sys
import time
from pathlib import Path

from . import build, dume, qa, sweep

USAGE = "usage: python3 -m bifrost.tick <ledger file> --repo CLONE --bundles FOLDER [--tests FILE] [--facts FOLDER [--pre-ci FOLDER]] [--orders FOLDER] [--feeds FOLDER] [--now SECONDS]"


def _quiet(fn, args):
    """Run one of the package's commands with its output kept. -> (exit, what it said on stderr, shortened)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = fn(args)
        except Exception as e:                                         # a command that raised could not run: said, never raised past the tick
            code = 2
            print(f"{type(e).__name__}: {e}"[:300], file=sys.stderr)
    return code if code in (0, 1, 2, 3) else 2, err.getvalue().strip()[:500], len([x for x in out.getvalue().splitlines() if x.strip()])


def take_in(ledger, now):
    gw = dume.Gateway(ledger, now=lambda: now)
    try:
        res = gw.replay()
    finally:
        gw.close()
    if res.get("refused"):
        raise ValueError(str(res["refused"]))
    return {"exit": 0, **{k: res[k] for k in ("applied", "duplicate", "rejected", "conflict", "waiting")}}


def _files(ledger, now, facts, jobs):
    """Each *.json of the named folders of `facts` through its command, once, oldest name first. `jobs`: (folder, the command, its arguments after the ledger
    file and before the facts file, the ones after it). Exit 0 and 1 are results: the file is moved to <facts>/done/. Exit 3 is "still owed": the file stays
    and is tried at the next tick, and that is no failure. Exit 2: the file stays and the step says why."""
    done, said, waits, notes, counts = Path(facts, "done"), [], [], [], {"passed": 0, "refused": 0, "could_not_run": 0, "owed": 0}
    for what, fn, first, more in jobs:
        folder = Path(facts, what)
        for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
            code, err, _ = _quiet(fn, [ledger, *first, str(f), "--now", str(now), "--queue", *more])
            counts[("passed", "refused", "could_not_run", "owed")[code]] += 1
            if code == 3:
                waits.append(f"{what}/{f.name}")
            if code == 2:
                said.append(f"{what}/{f.name}: {err}"[:300])
            if code == 1 and err:                                      # taken, with something to tell (a result line that was not queued)
                notes.append(f"{what}/{f.name}: {err}"[:300])
            if code in (2, 3):
                continue
            try:                                                       # checked and queued; a file that cannot be put away is checked again at the next tick
                done.mkdir(parents=True, exist_ok=True)                # (the outbox then answers "duplicate": the ledger holds the check once)
                to, n = done / f"{what}-{now}-{f.name}", 0
                while to.exists():
                    n += 1
                    to = done / f"{what}-{now}-{n}-{f.name}"
                os.replace(f, to)
            except OSError as e:
                said.append(f"{what}/{f.name}: checked, not put away: {type(e).__name__}: {e}"[:300])
    return {"exit": 2 if said else 0, **counts, **({"said": said} if said else {}), **({"waiting": waits[:50]} if waits else {}), **({"notes": notes[:50]} if notes else {})}


def checks(ledger, now, facts, pre_ci):
    """The facts files of the Build entry and exit checks."""
    got = _files(ledger, now, facts, [("entry", build.main, ["entry"], []), ("exit", build.main, ["exit"], ["--pre-ci", pre_ci] if pre_ci else [])])
    got.pop("owed")                                                    # a Build check is never owed
    return got


def qa_checks(ledger, now, facts, repo):
    """The facts files of the QA entry (<facts>/qa-entry) and the QA verdict (<facts>/qa-verdict): a verdict still owed waits in its folder."""
    return _files(ledger, now, facts, [("qa-entry", qa.main, ["entry"], ["--repo", repo]), ("qa-verdict", qa.main, ["verdict"], [])])


def qa_orders(ledger, now, folder):
    """The work orders of the checks the QA entries started (bifrost.qa starts), after the take-in, so an entry of this tick is ordered by this tick."""
    code, err, lines = _quiet(qa.main, [ledger, "starts", "--orders", folder, "--now", str(now)])
    return {"exit": code, "orders": lines, **({"said": err} if err else {})}


def swept(ledger, now, repo, bundles, tests):
    if not os.path.isdir(repo):
        raise ValueError(f"the clone {repo} is not there")
    code, err, lines = _quiet(sweep.main, [ledger, "--now", str(now), "--repo", repo, "--bundles", bundles, "--queue"] + (["--tests", tests] if tests else []))
    return {"exit": code, "envelopes": lines, **({"said": err} if err else {})}


def feed(ledger, now, feeds):
    cut = sweep.feed_cut(now) - sweep.DAY                             # the latest 04:00 Dubai at or before now
    out = Path(feeds, "retro-%s.jsonl" % datetime.datetime.fromtimestamp(cut, sweep.DUBAI).strftime("%Y-%m-%d"))
    if out.exists():
        return {"exit": 0, "file": str(out), "written": False}
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")                           # whole or not there: a tick that died while writing leaves no feed behind
    lines = sweep.retro_feed(ledger, cut, part)
    os.replace(part, out)
    return {"exit": 0, "file": str(out), "written": True, "lines": lines}


def main(argv=None):
    try:
        plain, opts = sweep.options(sys.argv[1:] if argv is None else argv, ("--now", "--repo", "--bundles", "--tests", "--facts", "--pre-ci", "--feeds", "--orders"), flags=())
        if len(plain) != 1 or "--repo" not in opts or "--bundles" not in opts or ("--pre-ci" in opts and "--facts" not in opts):
            raise ValueError(USAGE)
        ledger, now = plain[0], int(opts["--now"]) if "--now" in opts else int(time.time())
        if not os.path.isfile(ledger):
            raise ValueError(f"the ledger file {ledger} is not there")
        if not 0 < now < 10 ** 11:                                  # the year 5138: far past any clock, well inside what a date can hold
            raise ValueError(f"--now {now} is not a time a clock can show")
    except ValueError as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    plan = [("take in", lambda: take_in(ledger, now))]
    if "--facts" in opts:
        plan.append(("build", lambda: checks(ledger, now, opts["--facts"], opts.get("--pre-ci"))))
        if os.path.isdir(os.path.join(opts["--facts"], "qa-results")):   # the collector's lines first, taken in, so a verdict of this tick counts them
            plan.append(("qa results", lambda: {k: v for k, v in _files(ledger, now, opts["--facts"], [("qa-results", qa.main, ["results"], [])]).items() if k != "owed"}))
            plan.append(("take in", lambda: take_in(ledger, now)))
        if any(os.path.isdir(os.path.join(opts["--facts"], d)) for d in ("qa-entry", "qa-verdict")):
            plan.append(("qa", lambda: qa_checks(ledger, now, opts["--facts"], opts["--repo"])))
    plan += [("sweep", lambda: swept(ledger, now, opts["--repo"], opts["--bundles"], opts.get("--tests"))), ("take in", lambda: take_in(ledger, now))]
    if "--orders" in opts:
        plan.append(("qa orders", lambda: qa_orders(ledger, now, opts["--orders"])))
    if "--feeds" in opts:
        plan.append(("retro feed", lambda: feed(ledger, now, opts["--feeds"])))
    steps = []
    for name, step in plan:
        if name == "retro feed" and any(s["exit"] for s in steps if s["step"] == "take in"):
            steps.append({"step": name, "exit": 2, "said": "not written: a take-in of this tick could not run, the feed would miss what waits"})
            continue
        try:
            steps.append({"step": name, **step()})
        except Exception as e:                                         # whatever a step raises is said in the line; the steps after it still run
            steps.append({"step": name, "exit": 2, "said": f"{type(e).__name__}: {e}"[:500]})
    code = 2 if any(s["exit"] for s in steps) else 0
    print(json.dumps({"now": now, "time_dubai": datetime.datetime.fromtimestamp(now, sweep.DUBAI).strftime("%d-%m-%Y %H:%M"), "exit": code, "steps": steps}, sort_keys=True, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
