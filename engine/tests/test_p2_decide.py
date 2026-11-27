"""P2 done list, one test per box (plan P2 boxes 1-7). Run: cd engine && python3 -m unittest tests.test_p2_decide"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from bifrost import decider

ROOT = decider.ROOT
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())
NODE = ["node"]


def ctx_for(row):
    st = {"state": row["from"][0], "work": "active", "done_check_failed": False}
    st.update({k: v for k, v in row["ctx"].items() if k in ("work", "done_check_failed")})
    return None if row["from"][0] == "none" else st


def event_for(row):
    ev = {"type": row["event"]}
    for k, v in row["when"].items():
        ev[k] = v[0] if isinstance(v, list) else v
    return ev


class P2(unittest.TestCase):
    def test_1_one_case_per_transition_row_generated_from_the_file(self):
        n = 0
        for row in RULES["rows"]:
            with self.subTest(row=row["id"]):
                got = decider.decide(ctx_for(row), event_for(row))
                want = row["from"][0] if row["to"] == "=" else row["to"]
                self.assertTrue(got["ok"], got)
                self.assertEqual((got["row"], got["state"]["state"]), (row["id"], want))
            n += 1
        self.assertEqual(n, len({r["id"] for r in RULES["rows"]}))

    def test_3_a_move_not_in_the_file_is_refused_and_the_state_is_unchanged(self):
        st = {"state": "2", "work": "active", "done_check_failed": False}
        got = decider.decide(st, {"type": "QA_PASSED"})
        self.assertEqual((got["ok"], got["state"]), (False, st))
        self.assertIn("no row", got["refused"])

    def test_4_a_hand_merge_in_stage_2_is_5_with_outside_pipeline(self):
        got = decider.decide({"state": "2", "work": "active", "done_check_failed": False}, {"type": "MERGED", "github_fact": True})
        self.assertEqual((got["ok"], got["state"]["state"], got["outside_pipeline"]), (True, "5", True))
        hold = {"state": "4R", "work": "hold", "done_check_failed": False}      # a decision on a held row: only Wanda or Alan (design: "Wanda or Alan, logged")
        self.assertFalse(decider.decide(hold, {"type": "DECISION_RECORDED", "route": "other_route", "actor": "Cap"})["ok"])
        self.assertEqual(decider.decide(hold, {"type": "DECISION_RECORDED", "route": "other_route", "actor": "Wanda"})["state"]["state"], "0")
        qa = {"state": "3", "work": "active", "done_check_failed": False}      # new head: results void, delta read; a computed merge of main: no new read
        self.assertEqual(decider.decide(qa, {"type": "HEAD_CHANGED"})["effects"]["read"], "delta_on_new_commits")
        self.assertEqual(decider.decide(qa, {"type": "HEAD_CHANGED", "only_merge_of_main": True})["effects"]["read"], "none")
        self.assertEqual(decider.pickup_event("owner")["actor"], "owner")
        self.assertEqual(decider.pickup_event("other", "delegate", "the owner 23:40: go")["quote"], "the owner 23:40: go")
        for bad in (("other",), ("other", "delegate", " "), ("delegate",)):
            with self.assertRaises(ValueError):
                decider.pickup_event(*bad)

    def test_4b_what_a_row_sets_is_applied_and_a_typed_claim_is_not(self):
        rows = {r["id"]: r for r in RULES["rows"]}
        for r in rows.values():      # every row's work / done_check_failed effect shows in the stored state (kills a mutation that ignores them)
            for k in ("work", "done_check_failed"):
                if k in r["effect"]:
                    got = decider.decide(ctx_for(r), event_for(r))
                    self.assertEqual(got["state"][k], r["effect"][k], (r["id"], k))
        got = decider.decide({"state": "2", "work": "active", "done_check_failed": False}, {"type": "QA_PASSED", "result": "pass", "outside_pipeline": True})
        self.assertFalse(got.get("outside_pipeline"), got)      # a typed outside_pipeline is not honoured
        self.assertFalse(decider.decide(None, {"type": "MERGED"})["ok"])      # no row and no github_fact: refused, not recorded
        self.assertFalse(decider.decide({"state": "9", "work": "active", "done_check_failed": False}, {"type": "QA_PASSED"})["ok"])      # unknown state: a refusal, not a crash
        self.assertFalse(decider.decide({"state": "constructor", "work": "active", "done_check_failed": False}, {"type": "QA_PASSED"})["ok"])      # an object key is not a state

    def test_5_the_diagram_is_regenerated_and_equals_the_checked_in_file(self):
        p = subprocess.run(["node", "xstate/diagram.mjs"], cwd=ROOT / "engine", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, (ROOT / "engine" / "diagrams" / "stages-xstate.mmd").read_text())

    def test_6_a_batch_equals_single_calls_and_no_node_is_left_running(self):
        names = ["TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "QA_PASSED", "BUILD_EXIT_CHECKED", "QA_PASSED", "MERGED"]
        events = [{"type": t, "result": "pass"} for t in names]
        batch = decider.decide_batch(None, events)
        st, singles = None, []
        for e in events:
            r = decider.decide(st, e)
            singles.append(r)
            if r["ok"]:
                st = r["state"]
        self.assertEqual(batch["results"], singles)
        self.assertEqual(batch["state"], st)
        left = [l for l in subprocess.run(["ps", "-o", "args=", "--ppid", str(os.getpid())], capture_output=True, text=True).stdout.splitlines() if "decide.mjs" in l]
        self.assertEqual(left, [])

    def _node_spy(self, d):
        """A node on PATH that logs its own pid (and, via exec, is the real node), so every node the decider starts is counted."""
        real = subprocess.run(["which", "node"], capture_output=True, text=True).stdout.strip()
        log = Path(d) / "pids"
        spy = Path(d) / "node"
        spy.write_text('#!/bin/sh\nif [ "$1" = decide.mjs ]; then echo $$ >> "%s"; fi\nexec "%s" "$@"\n' % (log, real))
        spy.chmod(0o755)
        return log

    def test_6b_a_batch_is_one_node_call_for_many_events(self):
        names = ["TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "QA_PASSED"]
        events = [{"type": t, "result": "pass"} for t in names]
        with tempfile.TemporaryDirectory() as d:
            log = self._node_spy(d)
            old = os.environ["PATH"]
            os.environ["PATH"] = d + os.pathsep + old
            try:
                decider.decide_batch(None, events)
                one = log.read_text().split()
                st = None
                for e in events:
                    r = decider.decide(st, e)
                    st = r["state"] if r["ok"] else st
                many = log.read_text().split()
            finally:
                os.environ["PATH"] = old
        self.assertEqual(len(one), 1)
        self.assertEqual(len(many) - len(one), len(events))

    def test_6c_no_node_process_is_alive_after_a_batch_or_a_single_call(self):
        events = [{"type": "TICKET_CREATED", "result": "pass"}, {"type": "READY_CHECK_PASSED", "result": "pass"}]
        with tempfile.TemporaryDirectory() as d:
            log = self._node_spy(d)
            old = os.environ["PATH"]
            os.environ["PATH"] = d + os.pathsep + old
            try:
                decider.decide_batch(None, events)
                decider.decide(None, events[0])
            finally:
                os.environ["PATH"] = old
            pids = [int(x) for x in log.read_text().split()]
        self.assertEqual(len(pids), 2)
        for pid in pids:
            with self.assertRaises(ProcessLookupError, msg="node %d still alive" % pid):
                os.kill(pid, 0)

    def test_7_a_node_that_is_not_the_pinned_version_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            fake = Path(d) / "node"
            fake.write_text("#!/bin/sh\necho v20.0.0\n")
            fake.chmod(0o755)
            old = os.environ["PATH"]
            os.environ["PATH"] = d + os.pathsep + old
            try:
                with self.assertRaises(decider.WrongNode):
                    decider.decide(None, {"type": "TICKET_CREATED"})
            finally:
                os.environ["PATH"] = old

class P202DecideCall(unittest.TestCase):
    """P2-02: Python calls `node decide.mjs` with the stored state and the event on stdin, gets back the next state or a refusal."""
    QA = {"state": "2", "work": "active", "done_check_failed": False}

    def run_script(self, text):
        return subprocess.run(["node", "decide.mjs"], cwd=ROOT / "engine" / "xstate", input=text, capture_output=True, text=True)

    def test_p202_a_the_script_reads_state_and_event_from_stdin_and_answers_one_json_line(self):
        p = self.run_script(json.dumps({"state": None, "event": {"type": "TICKET_CREATED"}}))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(p.stdout.endswith("\n"))
        lines = p.stdout.splitlines()
        self.assertEqual(len(lines), 1)
        ans = json.loads(lines[0])
        self.assertEqual((ans["ok"], ans["state"]["state"]), (True, "0"))

    def test_p202_b_the_stored_state_on_stdin_decides_the_answer(self):
        ev = {"type": "TICKET_CREATED"}
        self.assertTrue(json.loads(self.run_script(json.dumps({"state": None, "event": ev})).stdout)["ok"])
        got = json.loads(self.run_script(json.dumps({"state": self.QA, "event": ev})).stdout)
        self.assertEqual((got["ok"], got["state"]), (False, self.QA))

    def test_p202_c_a_refusal_is_an_answer_with_exit_0_and_the_state_unchanged(self):
        p = self.run_script(json.dumps({"state": self.QA, "event": {"type": "NOPE"}}))
        got = json.loads(p.stdout)
        self.assertEqual((p.returncode, got["ok"], got["state"]), (0, False, self.QA))
        self.assertIn("no row", got["refused"])
        got = json.loads(self.run_script(json.dumps({"state": self.QA, "event": {}})).stdout)
        self.assertEqual((got["ok"], got["refused"], got["state"]), (False, "event has no type", self.QA))

    def test_p202_d_unreadable_stdin_gives_an_error_object_and_exit_2_never_a_state(self):
        p = self.run_script("not json")
        self.assertEqual(p.returncode, 2)
        got = json.loads(p.stdout)
        self.assertIn("error", got)
        self.assertNotIn("state", got)

    def test_p202_e_python_runs_node_decide_mjs_once_and_sends_state_and_event_on_stdin_only(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log"
            fake = Path(d) / "node"
            want = (ROOT / ".nvmrc").read_text().strip()
            fake.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo v%s; exit 0; fi\n'
                            'echo "ARGV $*" >> "%s"; cat >> "%s"; echo >> "%s"\n'
                            'echo \'{"ok": true, "state": {"state": "0", "work": "active", "done_check_failed": false}}\'\n' % (want, log, log, log))
            fake.chmod(0o755)
            old = os.environ["PATH"]
            os.environ["PATH"] = d + os.pathsep + old
            try:
                got = decider.decide(self.QA, {"type": "QA_PASSED"})
            finally:
                os.environ["PATH"] = old
            self.assertEqual(got["state"]["state"], "0")      # the answer is the script's, passed through
            lines = log.read_text().splitlines()
            self.assertEqual(lines[0], "ARGV decide.mjs")      # one call, the script name the only argument
            self.assertEqual(len(lines), 2)
            self.assertEqual(json.loads(lines[1]), {"state": self.QA, "event": {"type": "QA_PASSED"}})

    def test_p202_f_a_script_error_is_raised_not_returned_as_a_state(self):
        with tempfile.TemporaryDirectory() as d:
            want = (ROOT / ".nvmrc").read_text().strip()
            fake = Path(d) / "node"
            fake.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo v%s; exit 0; fi\ncat >/dev/null; echo \'{"error": "boom"}\'; exit 2\n' % want)
            fake.chmod(0o755)
            old = os.environ["PATH"]
            os.environ["PATH"] = d + os.pathsep + old
            try:
                with self.assertRaises(RuntimeError) as cm:
                    decider.decide(None, {"type": "TICKET_CREATED"})
            finally:
                os.environ["PATH"] = old
            self.assertIn("boom", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
