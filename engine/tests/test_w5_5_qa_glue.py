"""W5-5 glue (LIMIT: the node check asserts the state only, not the T16 fields): the QA Server run of the fixture pair (#410 PASS, #411 FAIL: a deleted test) -> the verdict -> the engine through decide.mjs. The run files are built in the
format the QA Lead relayed (NOT MEASURED here), not read from the server."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from bifrost import qa, qa_glue as g

XDIR = Path(__file__).resolve().parents[1] / "xstate"
H = "506b6119" + "0" * 32
AT = "2026-11-28T17:45:00+04:00"
NEED = qa.required({"size": "S", "risk": "none"}, qa.computed(10, ["engine/a.py"]))
HON_OK = {"ok": True, "files": ["tests/test_x.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}
HON_BAD = dict(HON_OK, ok=False, deleted=["tests/test_x.py: T.test_b"])


PASS_TEXT = "honesty ok; tests: test_w5_5_qa_fixture ok; scope/read/by-eye/CI NOT RUN here"


def run_dir(verdict, hon, rest=None):
    """The real file shapes (checked with cat -A by the QA Lead): one line QA <pr> <head8> <VERDICT> <rest>; the checker's --json with 2-space indent; no run id, no time."""
    d = tempfile.mkdtemp()
    rest = rest if rest is not None else (PASS_TEXT if verdict == "PASS" else "test_honesty")
    Path(d, "verdict.txt").write_text(f"QA 410 {H[:8]} {verdict} {rest}\n")
    if hon is not None:
        Path(d, "test_honesty.json").write_text(json.dumps(hon, indent=2) + "\n")
    Path(d, "test_honesty.err").write_text("")
    return d


def runs(n, conclusion, status="completed", head=H):
    return [{"name": g.CI_CHECK, "status": status, "conclusion": conclusion, "head_sha": head} for i in range(n)]


def engine(event):
    """State 3 (QA) -> the event, through node decide.mjs."""
    start = [{"type": t, **x} for t, x in (("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}))]
    req = {"state": None, "events": start + [event]}
    p = subprocess.run(["node", "decide.mjs"], cwd=XDIR, input=json.dumps(req), capture_output=True, text=True, timeout=30)
    out = json.loads(p.stdout)
    assert out["results"][3]["ok"], out
    return out["results"][4], out["state"]


def lines(hon_line, scope="pass", ci="pass"):
    return [hon_line, {"check": "scope", "head": H, "result": scope, "run_id": 1, "finished_at": AT}, {"check": "ci", "head": H, "result": ci, "run_id": 1, "finished_at": AT}]


class Glue(unittest.TestCase):
    def test_the_pass_run_gives_qa_passed_and_the_engine_moves_to_stage_4(self):
        hon = g.read_run(run_dir("PASS", HON_OK), "410", H, 1, AT)
        self.assertEqual(hon["result"], "pass")
        ev = g.verdict_event(NEED, lines(hon), H, "410")
        self.assertEqual(ev["type"], "QA_PASSED")
        r, st = engine(ev)
        self.assertEqual((r["ok"], st["state"]), (True, "4"))

    def test_the_fail_run_names_the_deleted_test_and_the_engine_sends_the_ticket_back_to_build(self):
        hon = g.read_run(run_dir("QA_FAILED", HON_BAD), "410", H, 1, AT)
        self.assertEqual((hon["result"], hon["deleted"]), ("fail", ["tests/test_x.py: T.test_b"]))
        ev = g.verdict_event(NEED, lines(hon), H, "410")
        self.assertEqual(ev["type"], "QA_FAILED")
        self.assertEqual(engine(ev)[1]["state"], "2")

    def test_ci_failure_and_scope_failure_together_are_one_qa_failed_whichever_is_first(self):
        hon = g.read_run(run_dir("PASS", HON_OK), "410", H, 1, AT)
        for scope, ci in (("fail", "pass"), ("pass", "fail"), ("fail", "fail")):
            self.assertEqual(g.verdict_event(NEED, lines(hon, scope, ci), H, "410")["type"], "QA_FAILED")

    def test_missing_or_unreadable_run_files_are_not_checked_and_no_event_follows(self):
        for d in (tempfile.mkdtemp(), run_dir("PASS", None), run_dir("NOT_CHECKED", HON_OK), run_dir("PASS", HON_BAD)):
            hon = g.read_run(d, "410", H, 1, AT)
            self.assertEqual(hon["result"], "not checked", d)
            self.assertIsNone(g.verdict_event(NEED, lines(hon), H, "410"))

    def test_a_failing_test_module_or_npm_ci_is_qa_failed_with_honesty_ok(self):
        d = run_dir("QA_FAILED", HON_OK, "tests:test_w5_5_qa_fixture npm_ci")
        self.assertEqual(g.server_verdict(d), ("QA_FAILED", ["tests:test_w5_5_qa_fixture", "npm_ci"]))
        hon = g.read_run(d, "410", H, 1, AT)
        both = lines(hon) + [g.server_line(d, "410", H, 1, AT)]
        self.assertIsNone(g.verdict_event(NEED, lines(hon), H, "410"))                  # the check lines alone owe a verdict
        self.assertEqual(g.verdict_event(NEED, both, H, "410")["type"], "QA_FAILED")

    def test_an_older_failing_run_does_not_beat_a_newer_passing_run(self):
        old = g.server_line(run_dir("QA_FAILED", HON_OK, "tests:x"), "410", H, 1, AT)
        new = g.server_line(run_dir("PASS", HON_OK), "410", H, 2, "2026-11-28T18:00:00+04:00")
        hon = g.read_run(run_dir("PASS", HON_OK), "410", H, 2, "2026-11-28T18:00:00+04:00")
        self.assertEqual(g.verdict_event(NEED, lines(hon) + [old, new], H, "410")["type"], "QA_PASSED")
        self.assertEqual(g.verdict_event(NEED, lines(hon) + [new, old], H, "410")["type"], "QA_PASSED")

    def test_a_verdict_line_for_another_ticket_or_head_or_word_is_not_checked(self):
        d = run_dir("PASS", HON_OK)
        self.assertEqual(g.read_run(d, "999", H, 1, AT)["result"], "not checked")
        self.assertEqual(g.read_run(d, "410", "deadbeef" + "0" * 32, 1, AT)["result"], "not checked")
        self.assertEqual(g.read_run(d, "410", "short", 1, AT), None)
        self.assertEqual(g.read_run(run_dir("MAYBE", HON_OK), "410", H, 1, AT)["result"], "not checked")
        self.assertEqual(g.read_run(run_dir("PASS", HON_OK, "tests:x"), "410", H, 1, AT)["result"], "not checked")      # a PASS that names a failing module
        self.assertIsNone(g.server_line(run_dir("PASS", HON_OK, "tests:x"), "410", H, 1, AT))

    def test_a_bad_head_gives_no_event(self):
        hon = g.read_run(run_dir("PASS", HON_OK), "410", H, 1, AT)
        for bad in (None, "short", "z" * 40):
            self.assertIsNone(g.verdict_event(NEED, lines(hon), bad, "410"))

    def test_bad_input_is_not_checked_and_never_raises(self):
        self.assertIsNone(g.run_stamp(tempfile.mkdtemp()))
        hon = g.read_run(run_dir("PASS", HON_OK), "410", H, 1, AT)
        for bad in (None, "x", [None], [hon, 5]):
            self.assertIsNone(g.verdict_event(NEED, bad, H, "410"))

    def test_run_id_and_finish_time_come_from_the_file_mtime(self):
        d = run_dir("PASS", HON_OK)
        os.utime(os.path.join(d, "verdict.txt"), (1795971600, 1795971600))
        self.assertEqual(g.run_stamp(d), (1795971600, "2026-11-29T17:00:00+00:00"))

    def test_ci_check_runs_are_mapped_and_mac_and_mergify_are_ignored(self):
        f = lambda rs: g.ci_line(rs, "1712", H, 1, AT)["result"]
        self.assertEqual(g.CI_CHECK, "engine")                                                               # the real check-run of bifrost-ci.yml
        self.assertEqual(f([{"name": "engine", "status": "completed", "conclusion": "success", "head_sha": H}]), "pass")
        self.assertEqual(f([{"name": "engine", "status": "completed", "conclusion": "failure", "head_sha": H}]), "fail")
        self.assertEqual(f(runs(3, "success")), "pass")
        self.assertEqual(f(runs(2, "success") + runs(1, "failure")), "fail")
        self.assertEqual(f(runs(2, "success") + runs(1, "cancelled")), "not checked")
        self.assertEqual(f(runs(2, "success") + runs(1, None, "in_progress")), "not checked")
        self.assertEqual(f(runs(2, "success") + runs(1, "skipped")), "pass")
        self.assertEqual(f(runs(1, "success") + [{"name": "macos-shard-1", "status": "completed", "conclusion": "failure", "head_sha": H}, {"name": "Mergify Merge Protections", "status": "completed", "conclusion": "failure", "head_sha": H}]), "pass")
        self.assertEqual(f([]), "not checked")
        self.assertEqual(f(runs(2, "success") + runs(1, "failure", head="d" * 40)), "pass")                 # another head's run does not count
        self.assertEqual(f(runs(2, "success") + [{"name": "Argos", "status": "completed", "conclusion": "failure", "head_sha": H}, None]), "pass")  # unknown names and junk are ignored


if __name__ == "__main__":
    unittest.main()
