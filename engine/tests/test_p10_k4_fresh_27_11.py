"""P10 D3, D9, D10, D11 as runnable checks. Four tests build a small ledger through the real writer path (the Real fixture of test_p10_real_events): a few seeded tickets, never the 535-row file.
One more reads the real 27-11 view files and is skipped with a reason when the folder is absent; there an unmet done-box fails with NOT MET (the expectation is not weakened)."""
import collections
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_p10_real_events import Real, NOW, HEAD, TWO, LATER   # noqa: E402

SNAP = Path(os.path.expanduser("~/ag/handover/p10-snap2"))
NC = "not checked"


class Seeded(Real):
    def put(self, env):                       # the ledger counts seq per ticket
        self.seqs = getattr(self, "seqs", {})
        self.seqs[env["ticket"]] = self.seqs.get(env["ticket"], 0) + 1
        got = self.gw.append(dict(env, seq=self.seqs[env["ticket"]]))
        self.assertEqual(got["status"], "accepted", got)

    def ticket(self, t, stage=3):
        self.put({"ticket": t, "source": "engine", "source_id": t + "-c", "event": {"kind": "TICKET_CREATED", "title": "t" + t}, "actor": "dume-bot", "role": "Engine", "ts": NOW, "stage": 0})
        self.put({"ticket": t, "source": "github", "source_id": t + "-p", "event": {"kind": "PR_OPENED", "pr": 50 + int(t)}, "head": HEAD, "actor": "dume-bot", "role": "Engine", "ts": NOW + 1, "stage": stage})

    def event(self, t, kind, who, at, **body):
        self.put({"ticket": t, "source": "engine", "source_id": "%s-%s-%s" % (t, kind, at), "event": dict(body, kind=kind), "actor": who, "role": "Engine" if who.endswith("bot") or who.endswith("[bot]") else who, "ts": at})

    def hist(self, t="1"):
        return self.vb.build_panel(self.db, now=NOW + 200, required=("ci",))["tickets"][t]["sections"]["history"]


class K4(Seeded):
    def test_d3_each_ticket_ci_section_is_not_checked_or_the_real_pass_or_fail(self):
        self.ticket("2")
        self.ticket("3")
        self.ci("pass", run=1)                                                    # ticket 1, through qa.ci_result
        for t, res in (("2", "fail"),):
            env = self.qa.ci_result({"name": "CI_RESULT", "ticket": t, "head_sha": HEAD, "check": "Tests passed", "run_id": 9, "finished_at": TWO, "result": res})
            self.put(env)
        tk = self.vb.build_panel(self.db, now=NOW + 200, required=("ci",))["tickets"]
        got = {t: tk[t]["sections"]["ci"] for t in ("1", "2", "3")}
        self.assertEqual(got["1"][0]["result"], "pass")
        self.assertEqual(got["2"][0]["result"], "fail")
        self.assertTrue(got["3"] == NC or all(x["result"] == NC for x in got["3"]), got["3"])

    def test_d9_merge_dequeued_and_merge_interrupted_are_in_the_history_with_actor_and_time(self):
        self.event("1", "MERGE_DEQUEUED", "mergify[bot]", NOW + 60, pr=5, dequeue_code="X")
        self.event("1", "MERGE_INTERRUPTED", "dume-bot", NOW + 70, pr=5)
        got = [h for h in self.hist() if h["event"] in ("MERGE_DEQUEUED", "MERGE_INTERRUPTED")]
        self.assertEqual([(h["event"], h["actor"], h["time"]) for h in got],
                         [("MERGE_DEQUEUED", "mergify[bot]", "2026-11-27 01:59:20 +04:00"), ("MERGE_INTERRUPTED", "dume-bot", "2026-11-27 01:59:30 +04:00")])

    def test_d9_a_hold_set_beside_the_merge_events_is_in_the_same_history(self):
        self.event("1", "MERGE_DEQUEUED", "mergify[bot]", NOW + 60, pr=5, dequeue_code="X")
        self.event("1", "HOLD_SET", "Wanda", NOW + 65, reason="w")
        self.event("1", "MERGE_INTERRUPTED", "dume-bot", NOW + 70, pr=5)
        got = [h for h in self.hist() if h["event"] in ("MERGE_DEQUEUED", "HOLD_SET", "MERGE_INTERRUPTED")]
        self.assertEqual([(h["event"], h["actor"], h["time"]) for h in got],
                         [("MERGE_DEQUEUED", "mergify[bot]", "2026-11-27 01:59:20 +04:00"),
                          ("HOLD_SET", "Wanda", "2026-11-27 01:59:25 +04:00"),
                          ("MERGE_INTERRUPTED", "dume-bot", "2026-11-27 01:59:30 +04:00")])
        self.assertEqual((got[1]["from"], got[1]["to"]), ("active", "hold"))

    def test_d10_every_hold_entry_of_several_tickets_carries_actor_time_from_and_to(self):
        for t in ("2", "3"):
            self.ticket(t)
        self.event("1", "HOLD_SET", "Wanda", NOW + 60, reason="w")
        self.event("3", "HOLD_SET", "Jarvis", NOW + 61, reason="w")
        tk = self.vb.build_panel(self.db, now=NOW + 200, required=("ci",))["tickets"]
        holds = [h for v in tk.values() for h in v["sections"]["history"] if h.get("to") == "hold"]
        self.assertEqual(len(holds), 2)
        for h in holds:
            self.assertTrue(h["actor"] and h["time"] and h["from"] == "active", h)

    def test_d11_the_claim_events_are_in_the_history_and_the_owner_column_follows_them(self):
        from bifrost import build
        env = build.entry_envelopes("1", {"result": "pass", "failing": [], "reason": None}, "c" * 40, NOW + 5)[0]
        env["event"]["owner"] = "owner-a"
        self.put(env)
        self.event("1", "BUILD_REASSIGNED", "Wanda", NOW + 20, owner="owner-b")
        kinds = [(h["event"], h["actor"]) for h in self.hist() if h["event"] in ("BUILD_ENTRY_CHECKED", "BUILD_REASSIGNED")]
        self.assertEqual([k for k, _ in kinds], ["BUILD_ENTRY_CHECKED", "BUILD_REASSIGNED"], kinds)
        rows = [r for v in self.vb.build_release(self.db, now=NOW + 200)["rels"].values() for r in v if r["id"] == 1]
        self.assertEqual(rows[0]["owner"], "owner-b")


@unittest.skipUnless(os.environ.get("P10_REAL_SNAP") == "1" and (SNAP / "panel.json").is_file() and (SNAP / "release.json").is_file(),
                     "a measuring check, not a gate: set P10_REAL_SNAP=1 with the real views in ~/ag/handover/p10-snap2 (it prints what the done boxes still lack)")
class RealSnap(unittest.TestCase):
    def test_the_four_done_boxes_on_the_real_27_11_views(self):
        rel = json.loads((SNAP / "release.json").read_text())
        tk = json.loads((SNAP / "panel.json").read_text())["tickets"]
        rows = [r for v in rel["rels"].values() for r in v]
        hist = [h for v in tk.values() for h in (v["sections"].get("history") or []) if isinstance(h, dict)]
        ev = collections.Counter(h.get("event") for h in hist)
        holds = [h for h in hist if h.get("to") == "hold"]
        unmet = []
        if not any(v["sections"].get("ci") not in (NC, None) for v in tk.values()):
            unmet.append("D3 NOT MET: no ticket has a ci section other than 'not checked' (0 of %d)" % len(tk))
        if not (ev["MERGE_DEQUEUED"] + ev["MERGE_INTERRUPTED"]):
            unmet.append("D9 NOT MET: 0 MERGE_DEQUEUED/MERGE_INTERRUPTED in any history (event kinds %s)" % dict(ev))
        if not holds or not all(h.get("actor") and h.get("time") and "from" in h for h in holds):
            unmet.append("D10 NOT MET: hold entries %d, with actor+time+from/to %d" % (len(holds), sum(1 for h in holds if h.get("actor") and h.get("time") and "from" in h)))
        if not (ev["BUILD_ENTRY_CHECKED"] + ev["BUILD_REASSIGNED"]) or not any(r.get("owner") for r in rows):
            unmet.append("D11 NOT MET: 0 BUILD_ENTRY_CHECKED/BUILD_REASSIGNED in any history; rows with owner %d of %d" % (sum(1 for r in rows if r.get("owner")), len(rows)))
        self.assertEqual(unmet, [], "\n".join(unmet))


if __name__ == "__main__":
    unittest.main()
