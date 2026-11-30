"""P3 (row 1815, plan C7c): the QA start decision. Each sweep, for every ticket at stage 3 (QA), decide whether one `qa_run.sh --repo DIR --head SHA --base SHA` is due on its current head
(tools/qa_server/qa_run.sh:4,16-17,24) and list the stale facts folder to clear first. Pure, no clock, no GitHub, no git, no file read: the caller gathers the facts and hands in `start`.
SHADOW first (plan O8): unless live is exactly True nothing is started. Q1 (Romanoff 30-11): this module only LISTS the stale folder in `clear`; the caller's `start` removes it before the run.

tickets: {ticket: {"stage": int}}; only stage 3 is looked at (facts_of is not called for the others).
facts_of(ticket) -> {"repo": dir, "head": full sha, "base": full sha, "verdict_heads": heads that already have a QA verdict, "facts_verdict": bool (the head's facts folder holds a verdict file)} or None (not gathered).
done: {(ticket, head)} already started (the `started` of an earlier sweep). start(item) with item {ticket, repo, head, base, clear, command} is called only when live is True.
-> {"shadow", "starts": int, "items": [{ticket, repo, head, base, clear, command}] (each start due, shadow or live), "started": [(ticket, head)] (live and the start did not raise), "not_checked": [{ticket, why}]}
A bad sha, no repo, facts not gathered, or a start that raised is NOT CHECKED, listed, never a pass; the other tickets are still started. A raised start is not in `started`, so the next sweep takes the head again."""
import re

STAGE = 3
SCRIPT = "qa_run.sh"
SHA = re.compile(r"[0-9a-f]{40}\Z")


class DriverError(RuntimeError):
    pass


def _full(x):
    return isinstance(x, str) and bool(SHA.match(x))


def drive_start(tickets, facts_of, live=False, start=None, done=()):
    live = live is True
    if live and not callable(start):
        raise DriverError("live needs a start function (start)")
    rep = {"shadow": not live, "starts": 0, "items": [], "started": [], "not_checked": []}
    seen = set(done)

    def nc(t, why):
        rep["not_checked"].append({"ticket": t, "why": why})
    for tk in sorted(tickets, key=str):
        t = tickets[tk]
        if not isinstance(t, dict) or t.get("stage") != STAGE:
            continue
        try:
            f = facts_of(tk)
        except Exception as e:
            nc(tk, "facts not read: %s" % str(e)[:80])
            continue
        if not isinstance(f, dict):
            nc(tk, "the facts were not gathered, no start decided")
            continue
        repo, head, base = f.get("repo"), f.get("head"), f.get("base")
        if not isinstance(repo, str) or not repo.strip():
            nc(tk, "no repo folder, no start")
            continue
        if not _full(head) or not _full(base):
            nc(tk, "the head or base is not a full sha, no start")
            continue
        verdicts = f.get("verdict_heads")
        if not isinstance(verdicts, (list, tuple, set, frozenset)):
            nc(tk, "verdict_heads was not read, no start decided")
            continue
        if not isinstance(f.get("facts_verdict"), bool):
            nc(tk, "facts_verdict was not read, no start decided")
            continue
        if head in verdicts:
            continue                                                 # this head has its verdict
        if (tk, head) in seen:
            continue                                                 # this head was started already
        seen.add((tk, head))
        clear = ["facts/local-" + head[:8]] if f["facts_verdict"] else []
        item = {"ticket": tk, "repo": repo, "head": head, "base": base, "clear": clear,
                "command": [SCRIPT, "--repo", repo, "--head", head, "--base", base]}
        if live:
            try:
                start(item)
            except Exception as e:
                nc(tk, "the start failed: %s: %s" % (type(e).__name__, str(e)[:80]))
                continue
            rep["starts"] += 1
            rep["started"].append((tk, head))
        rep["items"].append(item)
    return rep
