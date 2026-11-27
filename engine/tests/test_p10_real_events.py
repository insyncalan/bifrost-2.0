"""P10: the panel reads the check results the REAL engine writes. The ledger is built through the real writer path (qa.ci_result, qa._env, qa.entry, the gateway), never by hand-made rows.
A check result is a QA_CHECK_RESULT event: its body holds check (rule names in lower case: ci, mac, read, by_eye), head, result, run_id, finished_at; the result COLUMN is null."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

NOW = 1795730300                       # a little before 2026-11-27 02:00 +04:00
HEAD = "a" * 40
OLD = "b" * 40
TWO = "2026-11-27T02:00:00+04:00"
LATER = "2026-11-27T02:05:00+04:00"
VIEWS_CHECK = ENGINE / "tower" / "views_check.py"


class Real(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, qa
        import views_build
        import views_check
        self.dume, self.qa, self.vb, self.vc = dume, qa, views_build, views_check
        self.tmp = tempfile.TemporaryDirectory(prefix="p10r-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        self.out = os.path.join(self.tmp.name, "views")
        os.mkdir(self.out)
        self.gw = dume.Gateway(self.db, now=lambda: NOW + 3600, backup=False, catch_up=False)
        self.addCleanup(self.gw.close)
        self.seq = 0
        self.put({"ticket": "1", "source": "engine", "source_id": "1-c", "event": {"kind": "TICKET_CREATED", "title": "t"}, "actor": "dume-bot", "role": "Engine", "ts": NOW, "stage": 0})
        self.put({"ticket": "1", "source": "github", "source_id": "1-p", "event": {"kind": "PR_OPENED", "pr": 5}, "head": HEAD, "actor": "dume-bot", "role": "Engine", "ts": NOW + 1, "stage": 3})

    def put(self, env):
        self.seq += 1
        got = self.gw.append(dict(env, seq=self.seq))
        self.assertEqual(got["status"], "accepted", got)

    def ci(self, result="pass", run=7, at=TWO, head=HEAD, check="Tests passed"):
        env = self.qa.ci_result({"name": "CI_RESULT", "ticket": "1", "head_sha": head, "check": check, "run_id": run, "finished_at": at, "result": result})
        self.assertIsNotNone(env)
        self.put(env)

    def qa_result(self, check, result="pass", head=HEAD, run=1, at=NOW + 3):
        body = {"kind": "QA_CHECK_RESULT", "check": check, "head": head, "result": result, "run_id": run, "finished_at": at}
        self.put(dict(self.qa._env(1, "1:result:%s:%s:%s" % (check, head[:4], run), at, body, head), actor="dume-bot"))

    def panel(self, required=("ci",)):
        return self.vb.build_panel(self.db, now=NOW + 200, required=required)["tickets"]["1"]["sections"]

    def lines(self, required=("ci",)):
        return {x["check"]: x for x in self.panel(required)["ci"]}


class RealEvents(Real):
    def test_a_real_ci_pass_shows_pass_with_head_and_dubai_time(self):
        self.ci()
        line = self.lines()["ci"]
        self.assertEqual((line["result"], line["head"]), ("pass", HEAD))
        self.assertEqual(line["time"], "2026-11-27 02:00:00 +04:00")

    def test_a_real_read_on_the_current_head_fills_read_on_head_and_one_on_an_older_head_does_not(self):
        self.qa_result("read", head=OLD)
        self.ci()                                                   # the ticket's head follows its newest event: this one puts it back on HEAD
        self.assertEqual(self.panel(("ci", "read"))["read_on_head"], "not checked")
        self.qa_result("read", run=2)
        got = self.panel(("ci", "read"))["read_on_head"]
        self.assertEqual((got["result"], got["head"]), ("pass", HEAD))

    def test_after_a_risk_raised_the_gates_list_read_and_by_eye_with_their_real_results(self):
        for env in self.qa.entry("1", {"size": "S", "risk": "none"}, self.qa.computed(10, ["page.html"]), HEAD, NOW + 2)["envelopes"]:
            if env["event"]["kind"] == "RISK_RAISED":
                self.put(dict(env, actor="dume-bot"))
        self.qa_result("read", "pass", run=1)
        self.qa_result("by_eye", "fail", run=1)
        gates = {x["check"]: x["result"] for x in self.panel(("ci",))["gates"]}
        self.assertEqual(gates, {"ci": "not checked", "READ": "pass", "BY_EYE": "fail"})

    def test_a_real_fail_shows_fail_and_an_undecided_result_shows_not_checked(self):
        self.ci("fail", run=1)
        self.ci("running", run=2, at=LATER, check="macOS 14")
        lines = self.lines(("ci", "mac"))
        self.assertEqual(lines["ci"]["result"], "fail")
        self.assertEqual(lines["mac"]["result"], "not checked")

    def test_the_newer_finished_at_wins_even_when_it_was_written_first(self):
        self.ci("pass", run=1, at=LATER)
        self.ci("fail", run=2, at=TWO)
        self.assertEqual(self.lines()["ci"]["result"], "pass")
        self.assertEqual(self.lines()["ci"]["time"], "2026-11-27 02:05:00 +04:00")

    def test_views_check_exits_0_on_views_built_from_the_real_ledger_and_1_after_a_hand_edit(self):
        self.ci()
        self.qa_result("read")
        self.vb.build_all(self.db, self.out, required=("ci", "read"))
        run = lambda: subprocess.run([sys.executable, str(VIEWS_CHECK), "--db", self.db, "--views", self.out], capture_output=True, text=True, timeout=60)
        p = run()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        path = Path(self.out) / "panel.json"
        doc = json.loads(path.read_text())
        doc["tickets"]["1"]["sections"]["ci"][0]["result"] = "fail"
        path.write_text(json.dumps(doc))
        p = run()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("FAIL", p.stdout)

    def test_a_ledger_with_no_ticket_is_not_checked_never_a_pass(self):
        empty = os.path.join(self.tmp.name, "empty.db")
        self.dume.Gateway(empty, now=lambda: NOW, backup=False, catch_up=False).close()
        self.vb.build_all(empty, self.out)
        lines = []
        self.assertEqual(self.vc.main_new(["--db", empty, "--views", self.out], now=time.time(), out=lines.append), 1)
        self.assertTrue(any("no ticket" in x and "NOT_CHECKED" in x for x in lines), lines)


class HoldHistory(Real):
    def hold(self, kind, who, at, **body):
        self.put({"ticket": "1", "source": "engine", "source_id": "1-%s-%s" % (kind, at), "event": dict(body, kind=kind), "actor": who, "role": who, "ts": at})

    def test_a_real_hold_shows_in_history_with_who_when_and_the_work_states(self):
        self.hold("HOLD_SET", "Wanda", NOW + 60, reason="waiting")
        hist = self.panel()["history"]
        got = [h for h in hist if h.get("change") == "work_state"]
        self.assertEqual(len(got), 1, hist)
        self.assertEqual((got[0]["event"], got[0]["actor"], got[0]["time"], got[0]["from"], got[0]["to"]), ("HOLD_SET", "Wanda", "2026-11-27 01:59:20 +04:00", "active", "hold"))
        self.assertTrue(all("change" not in h for h in hist if h["event"] != "HOLD_SET"))

    def test_the_hold_being_lifted_is_a_second_entry_in_time_order(self):
        self.hold("HOLD_SET", "Wanda", NOW + 60, reason="waiting")
        self.hold("HOLD_RELEASED", "Jarvis", NOW + 120)
        hist = self.panel()["history"]
        self.assertEqual([(h["event"], h["from"], h["to"]) for h in hist[-2:]], [("HOLD_SET", "active", "hold"), ("HOLD_RELEASED", "hold", "active")])
        self.assertEqual(hist[-1]["actor"], "Jarvis")

    def test_views_check_exits_0_on_views_built_from_a_ledger_with_a_hold(self):
        self.hold("HOLD_SET", "Wanda", NOW + 60, reason="waiting")
        self.vb.build_all(self.db, self.out)
        p = subprocess.run([sys.executable, str(VIEWS_CHECK), "--db", self.db, "--views", self.out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class OwnerView(Real):
    """The owner of a release row is the claim's: body.owner of a BUILD_ENTRY_CHECKED that passed, or of a BUILD_REASSIGNED. Events are written through the gateway; the engine's own entry_envelopes makes the check envelope."""
    def claim(self, owner, result="pass", at=NOW + 5):
        from bifrost import build
        env = build.entry_envelopes("1", {"result": result, "failing": [], "reason": None}, "c" * 40, at)[0]
        env["event"]["owner"] = owner
        self.put(env)

    def owner(self):
        return [r["owner"] for rows in self.vb.build_release(self.db, now=NOW + 200)["rels"].values() for r in rows if r["id"] == 1][0]

    def test_the_owner_of_a_passed_entry_check_shows_and_stays_after_qa_and_merge(self):
        self.claim("owner-a")
        self.assertEqual(self.owner(), "owner-a")
        self.ci()
        self.qa_result("read")
        self.put({"ticket": "1", "source": "github", "source_id": "1-m", "event": {"kind": "MERGED", "pr": 5, "merge_sha": "d" * 40, "head_sha": HEAD, "merged_at": LATER}, "head": HEAD, "actor": "github", "role": "Engine", "ts": NOW + 300, "stage": 5})
        self.assertEqual(self.owner(), "owner-a")

    def test_a_failed_entry_check_naming_an_owner_and_an_owner_in_another_event_do_not_count(self):
        self.claim("owner-f", result="fail")
        self.put({"ticket": "1", "source": "engine", "source_id": "1-x", "event": {"kind": "HOLD_SET", "reason": "w", "owner": "owner-x"}, "actor": "Wanda", "role": "Wanda", "ts": NOW + 9})
        self.assertEqual(self.owner(), "")

    def test_a_later_reassignment_replaces_the_owner(self):
        self.claim("owner-a")
        self.put({"ticket": "1", "source": "engine", "source_id": "1-r", "event": {"kind": "BUILD_REASSIGNED", "owner": "owner-b"}, "actor": "Wanda", "role": "Wanda", "ts": NOW + 20})
        self.assertEqual(self.owner(), "owner-b")

    def test_a_reassignment_with_no_owner_shows_not_known_never_the_old_owner(self):
        self.claim("owner-a")
        self.put({"ticket": "1", "source": "engine", "source_id": "1-r1", "event": {"kind": "BUILD_REASSIGNED"}, "actor": "Wanda", "role": "Wanda", "ts": NOW + 20})
        self.assertEqual(self.owner(), "not known")
        self.put({"ticket": "1", "source": "engine", "source_id": "1-r2", "event": {"kind": "BUILD_REASSIGNED", "owner": "owner-b"}, "actor": "Wanda", "role": "Wanda", "ts": NOW + 30})
        self.assertEqual(self.owner(), "owner-b")                 # a later reassignment that names the new lead replaces "not known"

    def test_a_seeded_ticket_shows_its_release_and_a_real_merge_shows_its_pr(self):
        from bifrost import merged, seed
        rows = os.path.join(self.tmp.name, "rows.json")
        Path(rows).write_text(json.dumps({"rows": [{"row": 2, "stage": 2, "release": "1.3"}]}))
        self.gw.close()
        self.assertEqual(self._seed(seed, rows), 0)
        self.gw = self.dume.Gateway(self.db, now=lambda: NOW + 3600, backup=False, catch_up=False)
        self.seq = 2
        line = {"name": "MERGED", "ticket": "1", "pr": 5, "merge_sha": "d" * 40, "head_sha": HEAD, "time": LATER, "source_id": "1-m", "repo": "o/r"}
        self.put(merged.envelope(line))
        got = {r["id"]: r for rows in self.vb.build_release(self.db, now=NOW + 200)["rels"].values() for r in rows}
        self.assertEqual((got[2]["release"], got[1]["pr"]), ("1.3", 5))

    def _seed(self, seed, rows):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            return seed.main([rows, "--ledger", self.db, "--apply"])

    def test_views_check_exits_0_on_views_built_from_a_ledger_with_a_claim(self):
        self.claim("owner-a")
        self.vb.build_all(self.db, self.out)
        p = subprocess.run([sys.executable, str(VIEWS_CHECK), "--db", self.db, "--views", self.out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
