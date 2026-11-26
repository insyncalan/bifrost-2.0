"""Lang 26-11, head b4a66b6, N6. PROVISIONAL, ALAN (Wanda's DESIGN rulings 26-11 07:37, WO-M22714, on the 08:00 retro; build, boxes stay unticked).
The ruling, verbatim: "N6 show stage 6 and keep the escalation listed until resolved".

N6 (leads/Lang-nCases-1692807-25-11.md row N6; leads/Lang-W1-skeptic-d3b871ea-26-11.md item 4; tests-new/test_n2_n3_n6_25_11_lang.py): a PARTIAL row,
PARTS 1 of 2, part 1 merged, part 2's PR open, three red runs on one cause escalate loop 3 of the open part (Q11). An OLD LOG then holds MERGED of part 2
(event row inserted straight into the events table, then ledger.rebuild). The live MERGED is refused (core.mjs:1229); the old log still folds
(fold exception at :1229) and the row has parts 2 of 2 merged, but derive (core.mjs:177-197) shows it at (3, 'escalated to Head after 3 attempts ...')
until LOOP_RESOLVED 3 (by FDE; a Head signer is refused by the gate file's resolved_by).

Both halves of the ruling are tested:
  ShowStage6        "show stage 6": the wholly merged row is shown at stage 6 on every surface (state, tickets.stage, readapi.ticket, the report line,
                    the escalation's own line), before and after the resolution. RED on b4a66b6 where not built (shown at 3).
  EscalationListed  "keep the escalation listed until resolved": /api/escalations (readapi.escalations) keeps the loop-3 line of the row while it is
                    open, also after a refused resolution and a second rebuild, and drops it after LOOP_RESOLVED. GREEN on b4a66b6 except the line's stage.
NOT asserted (the ruling does not say): the words of blocked_by at stage 6; whether the live MERGED should be accepted; who may resolve.
Scratch databases only. Put next to the build's tests (sys.path: the build, then tests/)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402

RULING = '"N6 show stage 6 and keep the escalation listed until resolved" (Wanda 26-11 07:37, WO-M22714, PROVISIONAL, ALAN)'
E = XEngine()
REQ = list(E.config["required_checks"])
HA = "1a" * 20
H2 = "3c" * 20


class R:
    """The driver of tests-new/test_n2_n3_n6_25_11_lang.py (Lang 25-11), unchanged in what it does."""
    def __init__(self, t):
        self.con = db.migrate(db.connect()); self.t = t; self.n = 0; self.ts = 1_710_000_000
        self("Head", "CREATED", hash="h1", points=["P1"], author_actor="writer")

    def __call__(self, by, kind, **f):
        self.n += 1; self.ts += 60
        r = ledger.submit(self.con, {"ticket": self.t, "event": dict(f, kind=kind), "signed_by": by,
                                     "order_ref": f"{self.t}/{self.n}", "ts": self.ts}, E)
        return r["status"] if r["status"] != "rejected" else "REFUSED: " + r["reason"]

    def must(self, *a, **k):
        x = self(*a, **k); assert x == "accepted", (a, k, x); return self

    def raw_ins(self, by, ev):
        self.n += 1; self.ts += 60
        self.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                         (self.t, json.dumps(ev), by, f"{self.t}/{self.n}", self.ts, "{}", None, None))
        self.con.commit()

    @property
    def c(self):
        return json.loads(self.con.execute("select snapshot from tickets where ticket=?", (self.t,)).fetchone()[0])["context"]

    def st(self): return self.c["stage"], self.c["blocked_by"]

    def to(self, n, parts=None):
        m = self.must
        m("FDE", "REVIEW_APPROVE", hash=self.c["body_hash"], actor="rev", lint_ok=True); m("Product Manager", "READY_SIGNED", hash=self.c["body_hash"])
        m("Head", "BUILDER_ASSIGNED", builder="bob", points_hash=self.c["body_hash"])
        if parts: m("Head", "PARTS_SET", **parts)
        m("CI", "PR_OPENED", pr=41, head=HA, size=10); m("FDE", "MAP_DRAFTED", points={p: "Covered" for p in self.c["points"]}); m("CI", "CI_SCAN_GREEN", head=HA)
        if n >= 4: [m("CI", "CHECK_GREEN", name=x, head=HA) for x in REQ]
        if n >= 5: m("FDE", "READ_APPROVE", head=HA, actor="reader", points=self.c["points"])
        return self


def n6_row(t="n6"):
    """The N6 row of Lang-nCases-1692807-25-11.md: part 1 merged live, loop 3 of the open part 2 escalated, part 2 merged by an OLD LOG (raw row + rebuild)."""
    r = R(t).to(3, parts=dict(x=1, y=2, follow_up_id="T-2"))
    r("FDE", "MAP_DRAFTED", points={p: "Covered" for p in r.c["points"]})
    [r("CI", "CHECK_GREEN", name=n, head=HA) for n in REQ]
    r("FDE", "READ_APPROVE", head=HA, actor="reader", points=r.c["points"]); r("CI", "CHECK_GREEN", name="Scan", head=HA); r("CI", "MERGE_STATE", state="clean")
    r.must("Head", "MERGED", head=HA, merge_sha="8" * 40)
    r.must("CI", "PR_OPENED", pr=42, head=H2, size=10); r("FDE", "MAP_DRAFTED", points={p: "Covered" for p in r.c["points"]}); r("CI", "CI_SCAN_GREEN", head=H2)
    for _ in range(3):
        r("CI", "CHECK_RED", name=REQ[0], head=H2, cause="same"); r("CI", "CHECK_GREEN", name=REQ[0], head=H2)
    assert (r.c["loops"].get("3") or {}).get("escalated"), "setup: loop 3 of the open part should be escalated"
    [r("CI", "CHECK_GREEN", name=n, head=H2) for n in REQ]
    r("FDE", "READ_APPROVE", head=H2, actor="reader-2", points=r.c["points"]); r("CI", "CHECK_GREEN", name="Scan", head=H2); r("CI", "MERGE_STATE", state="clean")
    r.raw_ins("Head", {"kind": "MERGED", "head": H2, "merge_sha": "7" * 40})
    ledger.rebuild(r.con, E)
    c = r.c
    assert len(c["parts"]["merged"]) == c["parts"]["y"] == 2, ("setup: the old log should fold with parts 2 of 2 merged", c["parts"])
    assert (c["loops"].get("3") or {}).get("escalated"), "setup: after the fold loop 3 should still be escalated (nothing resolved it)"
    return r


def listed(r):
    return [e for e in readapi.escalations(r.con) if e["ticket"] == r.t and e["kind"] == "loop" and e["loop_stage"] == 3]


def shown(r):
    """The stage of the row on every surface that shows one."""
    row = r.con.execute("SELECT stage FROM tickets WHERE ticket=?", (r.t,)).fetchone()
    line = scheduler.state_line(r.t, r.c)
    return {"state": r.c["stage"], "tickets.stage": row[0], "readapi.ticket": readapi.ticket(r.con, r.t)["stage"],
            "report line": int(line.split(": ", 1)[1].split(" ", 1)[0])}


class ShowStage6(unittest.TestCase):
    """PROVISIONAL, ALAN. The first half of the ruling: "show stage 6"."""

    def assertSix(self, r, when):
        got = shown(r)
        self.assertEqual(got, {k: 6 for k in got},
                         "%s: the wholly merged N6 row (parts 2 of 2, loop 3 of the merged part escalated) must be shown at stage 6 %s; got %r, row %r"
                         % (RULING, when, got, r.st()))

    def test_shown_at_6_while_the_escalation_is_open(self):
        self.assertSix(n6_row(), "while the escalation is open")

    def test_shown_at_6_after_a_refused_resolution_and_a_second_rebuild(self):
        r = n6_row()
        self.assertTrue(r("Head", "LOOP_RESOLVED", stage=3, reason="x").startswith("REFUSED"), "setup: the gate file names FDE as the resolver of loop 3")
        ledger.rebuild(r.con, E)
        self.assertSix(r, "after a refused resolution and a second rebuild")

    def test_shown_at_6_after_the_resolution(self):
        r = n6_row()
        r.must("FDE", "LOOP_RESOLVED", stage=3, reason="cause named")
        self.assertSix(r, "after LOOP_RESOLVED 3")

    def test_the_escalation_line_shows_stage_6(self):
        got = [e["stage"] for e in listed(n6_row())]
        self.assertEqual(got, [6], "%s: the listed escalation of the N6 row must show the row at stage 6; got %r" % (RULING, got))


class EscalationListed(unittest.TestCase):
    """PROVISIONAL, ALAN. The second half of the ruling: "keep the escalation listed until resolved"."""

    def test_listed_after_the_old_log_merge(self):
        got = listed(n6_row())
        self.assertEqual(len(got), 1, "%s: the escalation of loop 3 must stay listed in /api/escalations after part 2 of 2 merged; got %r" % (RULING, got))
        self.assertEqual((got[0]["to"], got[0]["visible_to"]), ("Head", ["wanda"]), "%s: the listed line is the open escalation as it was told; got %r" % (RULING, got))

    def test_still_listed_after_a_refused_resolution_and_a_second_rebuild(self):
        r = n6_row()
        self.assertTrue(r("Head", "LOOP_RESOLVED", stage=3, reason="x").startswith("REFUSED"), "setup: the gate file names FDE as the resolver of loop 3")
        ledger.rebuild(r.con, E)
        self.assertEqual(len(listed(r)), 1, "%s: a refused resolution resolves nothing: the escalation stays listed; got %r" % (RULING, listed(r)))

    def test_not_listed_after_the_resolution(self):
        r = n6_row()
        r.must("FDE", "LOOP_RESOLVED", stage=3, reason="cause named")
        self.assertEqual(listed(r), [], "%s: once resolved (LOOP_RESOLVED 3 by FDE) the escalation is no longer listed; got %r" % (RULING, listed(r)))


if __name__ == "__main__":
    unittest.main()
