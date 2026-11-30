"""P3 (row 1814, plan C7b): the order file for tools/qa_submit.py {ticket, need, lines}, made from the check lines of one ticket on its exact head, so a stale line never reaches the ledger.
Pure, no clock, no GitHub, no ledger: the caller hands in `need` (qa.required), the current `head` and the lines it has (qa_results.result, qa_glue.ci_line, qa_glue.server_line). SHADOW first (plan O8): nothing is written unless live is exactly True.

build_order(ticket, head, need, lines) -> {"order": {ticket, need, lines}, "stale", "owed", "result"}
  ticket as text; need as given, but test_honesty, scope and ci must be True and read and by_eye a bool (else ValueError "not checked": the order cannot lower what blocks every ticket, same test as qa_submit.run).
  Only lines of `head` go in; a line of another head is listed in stale ({check, head, run_id}). One line a check: the newest by finished_at, a tie by the later in the list. A kept line is copied whole.
  owed = needed checks with no line on the head. result: "waiting" while a check is owed or a needed line is "not checked" (never turned into a pass), else "ready" (qa_submit asks the ledger for the verdict).
drive_order(tickets, facts_of, live=False, write=None) -> {"shadow", "items": [{ticket, result, order, stale, owed, why}], "writes": [ticket], "not_checked": [{ticket, why}]}
  facts_of(ticket) -> {"head", "need", "lines"} or None (not read): result "not checked", never a pass. An order is written (write(ticket, order)) only live and only with at least one line;
  a live run with no writer is refused; a write that raises is listed in not_checked and the other tickets are still written.
LIMIT: whether the ledger accepts a ci line through qa_submit is not decided here (Romanoff 30-11): the order carries the line it is given.
LIMIT: a ticket that fails on a missing id still writes its present lines when live (Wanda follow-up)."""
from bifrost import qa

NC = "not checked"
ALL_CHECKS = ("test_honesty", "scope", "ci", "read", "by_eye")


class DriverError(RuntimeError):
    pass


def _need_ok(need):
    return isinstance(need, dict) and all(need.get(c) is True for c in qa.ALWAYS) and all(isinstance(need.get(c), bool) for c in ("read", "by_eye"))


def build_order(ticket, head, need, lines):
    if not _need_ok(need):
        raise ValueError("not checked: need must say true for %s and true or false for read and by_eye (the order file cannot lower what blocks every ticket)" % ", ".join(qa.ALWAYS))
    if not isinstance(head, str) or not head:
        raise ValueError("not checked: no head")
    if not isinstance(lines, list):
        raise ValueError("not checked: no lines list")
    stale, best = [], {}
    for x in lines:
        if not isinstance(x, dict):
            stale.append({"check": None, "head": None, "run_id": None})
            continue
        if x.get("head") != head:
            stale.append({"check": x.get("check"), "head": x.get("head"), "run_id": x.get("run_id")})
            continue
        c = x.get("check")
        if c not in best or qa._when(x) >= qa._when(best[c]):
            best[c] = x
    kept = list(best.values())
    owed = [c for c in ALL_CHECKS if need.get(c) and c not in best]
    waiting = bool(owed) or any(best[c].get("result") == NC for c in ALL_CHECKS if need.get(c) and c in best)
    return {"order": {"ticket": str(ticket), "need": dict(need), "lines": kept}, "stale": stale, "owed": owed, "result": "waiting" if waiting else "ready"}


def drive_order(tickets, facts_of, live=False, write=None):
    live = live is True
    if live and not callable(write):
        raise DriverError("live needs a writer: write(ticket, order)")
    rep = {"shadow": not live, "items": [], "writes": [], "not_checked": []}

    def nc(t, why):
        rep["items"].append({"ticket": t, "result": NC, "order": None, "stale": [], "owed": [], "why": why})
        rep["not_checked"].append({"ticket": t, "why": why})
    for t in tickets:
        try:
            f = facts_of(t)
        except Exception as e:
            nc(t, f"facts not read: {str(e)[:80]}")
            continue
        if not isinstance(f, dict) or not isinstance(f.get("head"), str) or not f["head"] or not isinstance(f.get("lines"), list) or not isinstance(f.get("need"), dict):
            nc(t, "no head, no lines list or no need was read")
            continue
        try:
            r = build_order(t, f["head"], f["need"], f["lines"])
        except ValueError as e:
            nc(t, str(e)[:120])
            continue
        rep["items"].append({"ticket": t, "result": r["result"], "order": r["order"], "stale": r["stale"], "owed": r["owed"], "why": ""})
        if live and r["order"]["lines"]:
            try:
                write(t, r["order"])
                rep["writes"].append(t)
            except Exception as e:
                rep["not_checked"].append({"ticket": t, "why": f"write failed: {str(e)[:80]}"})
    return rep
