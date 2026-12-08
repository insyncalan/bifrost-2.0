"""Row 1914 (G11 C17): tools/auto_stamp_tick.py, the caller of bifrost/auto_stamp.drive. Facts come from a JSON file; the write and send commands are fake scripts. No network, no git, no ticket_lint."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import auto_stamp, ready  # noqa: E402
import auto_stamp_tick as tick  # noqa: E402
from test_g11_auto_stamp import BODY, CODES, H  # noqa: E402
from test_defect_2214 import StubKV  # noqa: E402

PY = sys.executable
LOGGER = "import sys;open(sys.argv[1],'a').write(sys.stdin.read()+'\\n')"
FAILER = "import sys;sys.exit(3)"


def lint(**over):
    r = {c: True for c in CODES + ["READY"]}
    r.update(over)
    return [{"code": c, "ok": ok} for c, ok in r.items()]


def fact(ticket="9", body=BODY, **kw):
    f = {"ticket": ticket, "body": body, "lead": "lead-a", "lint": lint(), "expected": CODES}
    f.update(kw)
    return f


class Tick(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = lambda n: os.path.join(self.d, n)
        self.lines = []
        self._kv = mock.patch.object(tick, "open_kv", lambda: StubKV({str(i): {"owner": "cap"} for i in range(20)}))
        self._kv.start()
        self.addCleanup(self._kv.stop)

    def facts(self, items, name="facts.json"):
        with open(self.p(name), "w") as f:
            json.dump(items, f)
        return self.p(name)

    def cmds(self, write_fail=False, send_fail=False):
        w = [PY, "-c", FAILER if write_fail else LOGGER + ";print('{\"ok\": true}')"] + ([] if write_fail else [self.p("w.log")])
        s = [PY, "-c", FAILER if send_fail else LOGGER] + ([] if send_fail else [self.p("s.log")])
        return ["--write-cmd", json.dumps(w), "--send-cmd", json.dumps(s)]

    def run_tick(self, *args):
        return tick.main(list(args), out=self.lines.append)

    def log(self, n):
        return open(self.p(n)).read().splitlines() if os.path.exists(self.p(n)) else []

    def dry_runs(self, facts, n=3):
        for _ in range(n):
            self.assertIn(self.run_tick("--facts", facts, "--state", self.p("st.json")), (0, 1))

    def live(self, facts, *extra, fail=False):
        return self.run_tick("--facts", facts, "--state", self.p("st.json"), "--live", "--requester", "me", *self.cmds(write_fail=fail), *extra)

    # shadow
    def test_shadow_prints_stamp_and_writes_nothing(self):
        r = self.run_tick("--facts", self.facts([fact()]))
        self.assertEqual(r, 0)
        self.assertTrue(any(l.startswith("stamp 9") for l in self.lines))
        self.assertTrue(any("shadow" in l for l in self.lines))
        self.assertEqual(self.log("w.log"), [])

    def test_a_failing_ticket_is_a_job_and_exit_1(self):
        r = self.run_tick("--facts", self.facts([fact(lint=lint(L2=False))]))
        self.assertEqual(r, 1)
        self.assertTrue(any(l.startswith("job 9") and "L2" in l for l in self.lines))

    def test_a_job_outranks_nothing_but_not_checked_outranks_a_job(self):
        r = self.run_tick("--facts", self.facts([fact(lint=lint(L2=False)), fact("8", expected=[])]))
        self.assertEqual(r, 2)

    def test_the_tick_says_it_does_not_run_ticket_lint(self):
        self.run_tick("--facts", self.facts([fact()]))
        self.assertTrue(any("does not run ticket_lint" in l for l in self.lines))

    # facts hostile
    def test_facts_missing_is_exit_2_and_no_write(self):
        self.assertEqual(self.run_tick("--facts", self.p("nope.json"), "--state", self.p("st.json"), "--live", "--requester", "me", *self.cmds()), 2)
        self.assertEqual(self.log("w.log"), [])

    def test_facts_invalid_json_is_exit_2(self):
        open(self.p("bad.json"), "w").write("{not json")
        self.assertEqual(self.run_tick("--facts", self.p("bad.json")), 2)

    def test_facts_wrong_shape_is_exit_2(self):
        self.assertEqual(self.run_tick("--facts", self.facts({"a": 1})), 2)
        self.assertEqual(self.run_tick("--facts", self.facts([{"body": BODY}], "b.json")), 2)

    def test_facts_without_flag_is_exit_2(self):
        self.assertEqual(self.run_tick(), 2)

    def test_lint_without_l8_less_expected_codes_is_refused(self):
        r = self.run_tick("--facts", self.facts([fact(expected=["L8"])]))
        self.assertEqual(r, 2)
        self.assertFalse(any(l.startswith("stamp") for l in self.lines))

    def test_a_missing_lint_code_is_not_checked_not_a_stamp(self):
        r = self.run_tick("--facts", self.facts([fact(lint=[x for x in lint() if x["code"] != "L2"])]))
        self.assertEqual(r, 2)
        self.assertTrue(any(l.startswith("not checked 9") for l in self.lines))

    def test_one_bad_ticket_does_not_kill_the_sweep(self):
        bad = fact("8", lint=lint() + [{"code": ["L1"], "ok": True}])
        r = self.run_tick("--facts", self.facts([bad, fact("9")]))
        self.assertEqual(r, 2)
        self.assertTrue(any(l.startswith("stamp 9") for l in self.lines))
        self.assertTrue(any(l.startswith("not checked 8") for l in self.lines))

    def test_duplicate_ticket_is_exit_2(self):
        self.assertEqual(self.run_tick("--facts", self.facts([fact(), fact()])), 2)

    # live gates
    def test_live_without_requester_is_refused(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        self.assertEqual(self.run_tick("--facts", f, "--state", self.p("st.json"), "--live", *self.cmds()), 2)
        self.assertEqual(self.log("w.log"), [])

    def test_live_without_state_is_refused(self):
        self.assertEqual(self.run_tick("--facts", self.facts([fact()]), "--live", "--requester", "me", *self.cmds()), 2)

    def test_live_without_commands_is_refused(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        self.assertEqual(self.run_tick("--facts", f, "--state", self.p("st.json"), "--live", "--requester", "me"), 2)

    def test_live_without_three_clean_dry_runs_is_refused(self):
        f = self.facts([fact()])
        self.dry_runs(f, 2)
        self.assertEqual(self.live(f), 2)
        self.assertEqual(self.log("w.log"), [])

    def test_a_not_checked_dry_run_resets_the_count(self):
        f = self.facts([fact()])
        self.dry_runs(f, 2)
        self.assertEqual(self.run_tick("--facts", self.facts([fact(expected=[])], "x.json"), "--state", self.p("st.json")), 2)
        self.dry_runs(f, 1)
        self.assertEqual(self.live(f, "--kv"), 2)
        self.dry_runs(f, 2)
        self.assertEqual(self.live(f, "--kv"), 0)
        self.assertEqual(len(self.log("w.log")), 1)

    def test_commands_must_be_a_json_argv_list_not_a_shell_string(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        r = self.run_tick("--facts", f, "--state", self.p("st.json"), "--live", "--requester", "me", "--write-cmd", "echo hi", "--send-cmd", "echo hi")
        self.assertEqual(r, 2)

    # live behaviour
    def test_live_writes_the_stamp_once_per_ticket_and_hash(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        self.assertEqual(self.live(f, "--kv"), 0)
        self.assertEqual(self.live(f, "--kv"), 0)
        w = self.log("w.log")
        self.assertEqual(len(w), 1)
        self.assertEqual(json.loads(w[0]), {"ticket": "9", "hash": H, "actor": "engine"})

    def test_a_failing_write_is_listed_and_not_marked_done(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        self.assertEqual(self.live(f, "--kv", fail=True), 2)
        self.assertTrue(any("not checked 9" in l and "write failed" in l for l in self.lines))
        st = json.load(open(self.p("st.json")))
        self.assertEqual(st["done"], [])
        self.assertEqual(self.live(f, "--kv"), 0)          # next sweep tries again and succeeds
        self.assertEqual(len(self.log("w.log")), 1)

    def test_a_missing_command_binary_is_not_checked(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        bad = json.dumps(["/nonexistent/cmd-xyz"])
        r = self.run_tick("--facts", f, "--state", self.p("st.json"), "--live", "--kv", "--requester", "me", "--write-cmd", bad, "--send-cmd", bad)
        self.assertEqual(r, 2)
        self.assertEqual(json.load(open(self.p("st.json")))["done"], [])

    def test_a_fail_sends_one_job_once(self):
        f = self.facts([fact(lint=lint(L2=False))])
        self.dry_runs(f)
        self.assertEqual(self.live(f, "--kv"), 1)
        self.assertEqual(self.live(f, "--kv"), 1)
        j = self.log("s.log")
        self.assertEqual(len(j), 1)
        self.assertEqual(json.loads(j[0])["job"], "make it compliant")
        self.assertEqual(self.log("w.log"), [])

    def test_an_old_stamp_is_not_reused_after_the_body_changes(self):
        f = self.facts([fact()])
        self.dry_runs(f)
        self.live(f, "--kv")
        new = BODY.replace("Size: M", "Size: S")
        self.assertNotEqual(ready.five_items_hash(new), H)
        f2 = self.facts([fact(body=new)], "f2.json")
        self.assertEqual(self.live(f2, "--kv"), 0)
        w = [json.loads(x) for x in self.log("w.log")]
        self.assertEqual([x["hash"] for x in w], [H, ready.five_items_hash(new)])
        self.assertFalse(auto_stamp.stamp_valid(w[0], ready.five_items_hash(new)))

    def test_unreadable_state_is_exit_2_and_no_write(self):
        f = self.facts([fact()])
        open(self.p("st.json"), "w").write("garbage")
        self.assertEqual(self.live(f), 2)
        self.assertEqual(self.log("w.log"), [])

    def test_malformed_state_fields_are_exit_2_not_checked_no_write_no_traceback(self):
        import contextlib
        import io
        f = self.facts([fact()])
        for bad in ('{"done": 5, "clean_dry": 3}', '{"done": [[1]], "clean_dry": 3}', '{"done": null, "clean_dry": 3}', '{"clean_dry": "x"}', '{"done": [1], "clean_dry": 3}', '{"done": [], "clean_dry": true}', "[]"):
            open(self.p("st.json"), "w").write(bad)
            self.lines = []
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                r = self.live(f)
            self.assertEqual(r, 2, bad)
            self.assertEqual(self.log("w.log"), [], bad)
            self.assertEqual(err.getvalue(), "", bad)
            self.assertTrue(any(l.lower().startswith("not checked") for l in self.lines), bad)

    def test_drive_raising_is_exit_2_not_checked_no_traceback(self):
        import contextlib
        import io
        orig = auto_stamp.drive
        auto_stamp.drive = lambda *a, **k: 1 / 0
        try:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                r = self.run_tick("--facts", self.facts([fact()]))
        finally:
            auto_stamp.drive = orig
        self.assertEqual((r, err.getvalue()), (2, ""))
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in self.lines))


if __name__ == "__main__":
    unittest.main()
