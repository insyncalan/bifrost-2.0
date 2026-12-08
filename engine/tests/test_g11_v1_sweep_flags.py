"""G11 V1 row NEW-N11a: every sweep rung flag becomes exactly one message per recipient (pure, sends nothing). The report is the REAL sweep_runner.run over the real sweep.json."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "engine"))
from bifrost import notifier, sweep_flags, sweep_runner  # noqa: E402

H = 3600
SWEEP = sweep_runner.load()
DL = "before the next sweep"
ROWS = {"101": {"owner": "Hawkeye"}}


def report(stage, hour, verdict=False, data=None, ticket="101"):
    names = SWEEP["clocks"][str(stage)]
    t = {"stage": stage, "events": [{"event": names[0], "ts": 0}] if names else [], "entered": 0}
    d = {"x": 1} if data is None else data
    return sweep_runner.run({ticket: t}, hour * H + 10, lambda n, tk: d, lambda n, tk, dd: verdict, sweep=SWEEP)


def rung_escalate(stage, hour):
    for r in SWEEP["rungs"]:
        h = r["hour"]
        if r["stage"] == stage and (h == hour or (isinstance(h, dict) and hour >= h["from"])) and "fail" in r["action"]:
            return r["action"]["fail"]["escalate"]
    raise AssertionError("no rung")


class Base(unittest.TestCase):
    def one(self, stage, hour, reason, key, once=False, to=None):
        msgs, nc = sweep_flags.messages(report(stage, hour), ROWS, {})
        want = to if to is not None else rung_escalate(stage, hour)
        self.assertTrue(want)
        self.assertEqual([m["to"] for m in msgs], want)
        for m in msgs:
            self.assertEqual((m["ticket"], m["reason"], m["deadline"], m["key"], m["once"]), ("101", reason, DL, key, once))
        self.assertEqual(nc, [])
        return msgs


class Table(unittest.TestCase):
    def test_every_failing_rung_of_sweep_json_has_one_flag_and_no_other(self):
        want = {sweep_flags.flag_id(r["stage"], r["hour"]) for r in SWEEP["rungs"] if "fail" in r["action"]}
        self.assertEqual(len(want), 13)
        self.assertEqual(set(sweep_flags.FLAGS), want)
        self.assertEqual(sweep_flags.DEADLINE, DL)

    def test_pass_not_checked_waiting_and_log_only_rungs_give_no_message(self):
        self.assertEqual(sweep_flags.messages(report(2, 5, verdict=True), ROWS, {}), ([], []))
        rep = sweep_runner.run({"101": {"stage": 2, "events": [{"event": "BUILD_ENTRY_CHECKED", "ts": 0}], "entered": 0}}, 5 * H, lambda n, t: None, lambda n, t, d: False, sweep=SWEEP)
        self.assertEqual(rep["items"][0]["result"], "not checked")
        self.assertEqual(sweep_flags.messages(rep, ROWS, {})[0], [])
        self.assertEqual(sweep_flags.messages(report(2, 3), ROWS, {})[0], [])   # waiting
        self.assertEqual(sweep_flags.messages(report(2, 2), ROWS, {})[0], [])   # log only
        self.assertEqual(sweep_flags.messages(report(3, 0), ROWS, {})[0], [])   # empty action


class Intake(unittest.TestCase):
    def go(self, stage, flags):
        return sweep_flags.messages(report(stage, 3, data={"flags": flags}), ROWS, {"101": {"flags": flags}})

    def test_flag_a_is_one_message_to_the_owner(self):
        msgs, nc = self.go(1, [{"ticket": "101", "flag": "a", "why": "no hash"}])
        self.assertEqual(nc, [])
        self.assertEqual(len(msgs), 1)
        m = msgs[0]
        self.assertEqual((m["to"], m["reason"], m["deadline"], m["key"], m["ticket"]), ("Hawkeye", "sweep flag intake (a) at stage 1: no hash", DL, "sweep-intake-a", "101"))

    def test_flag_b_is_one_message_to_the_owner(self):
        msgs, _ = self.go(1, [{"flag": "b", "why": "hash differs"}])
        self.assertEqual([(m["to"], m["reason"], m["key"]) for m in msgs], [("Hawkeye", "sweep flag intake (b) at stage 1: hash differs", "sweep-intake-b")])
        msgs, _ = self.go(0, [{"flag": "b", "why": "hash differs"}])
        self.assertEqual(msgs[0]["reason"], "sweep flag intake (b) at stage 0: hash differs")

    def test_flag_c_is_one_message_and_two_flags_are_two_messages(self):
        msgs, _ = self.go(1, [{"flag": "c", "why": "stage differs"}])
        self.assertEqual([(m["to"], m["reason"], m["key"]) for m in msgs], [("Hawkeye", "sweep flag intake (c) at stage 1: stage differs", "sweep-intake-c")])
        msgs, _ = self.go(1, [{"flag": "a", "why": "x"}, {"flag": "c", "why": "y"}])
        self.assertEqual(sorted(m["key"] for m in msgs), ["sweep-intake-a", "sweep-intake-c"])
        msgs, _ = self.go(1, [{"flag": "c", "why": "y"}, {"flag": "c", "why": "y"}])
        self.assertEqual(len(msgs), 1)


class Rungs(Base):
    def test_build_hour_1_branch_is_one_message_to_the_owner(self):
        self.one(2, 1, "sweep flag branch: Build hour 1, the ticket has no branch", "sweep-branch", to=["Hawkeye"])

    def test_build_hour_5_build_stopped_goes_to_each_escalate_name(self):
        m = self.one(2, 5, "sweep flag BUILD_STOPPED: Build hour 5, no movement, the ticket is red", "sweep-build-stopped")
        self.assertEqual(len(m), 2)

    def test_qa_hour_2_is_one_message_per_recipient(self):
        self.one(3, 2, "sweep flag QA hour 2: a blocking check has no result", "sweep-qa-2")

    def test_qa_timeout_hour_3_is_one_message_per_recipient(self):
        self.one(3, 3, "sweep flag QA_TIMEOUT: QA hour 3, a blocking check has no result", "sweep-qa-timeout")

    def test_ready_to_merge_hour_2(self):
        self.one(4, 2, "sweep flag Ready to Merge hour 2: still in the stage", "sweep-rtm-2")

    def test_ready_to_merge_hour_4(self):
        self.assertEqual(len(self.one(4, 4, "sweep flag Ready to Merge hour 4: still in the stage", "sweep-rtm-4")), 2)

    def test_ready_to_merge_hour_6(self):
        self.assertEqual(len(self.one(4, 6, "sweep flag Ready to Merge hour 6: still in the stage", "sweep-rtm-6")), 2)

    def test_rework_hour_2(self):
        self.one("4R", 2, "sweep flag Rework hour 2: still in the stage", "sweep-rework-2")

    def test_rework_hour_4(self):
        self.assertEqual(len(self.one("4R", 4, "sweep flag Rework hour 4: still in the stage", "sweep-rework-4")), 2)

    def test_merged_hour_0_done_check(self):
        self.one(5, 0, "sweep flag Merged hour 0: the done check did not pass", "sweep-merged-0")

    def test_merged_hour_1_on_not_in_a_cut_is_once(self):
        for h in (1, 2, 9):
            m = self.one(5, h, "sweep flag Merged hour %d: not in a cut yet" % h, "sweep-merged-cut", once=True)
            self.assertEqual(len(m), 2)


class Text(unittest.TestCase):
    def test_text_is_built_by_the_notifier_form_cleaned_and_a_missing_owner_is_kept(self):
        rep = report(2, 5, ticket="101")
        for m in sweep_flags.messages(rep, ROWS, {})[0]:
            self.assertEqual(notifier._text(m["ticket"], m["reason"], m["deadline"]), "%s %s %s" % (m["reason"], m["ticket"], DL))
        flags = [{"flag": "a", "why": "line1\nline2\x00\t" + "z" * 400}]
        msgs, _ = sweep_flags.messages(report(1, 3, ticket="1\n2", data={"flags": flags}), {"1\n2": {"owner": "O"}}, {"1\n2": {"flags": flags}})
        m = msgs[0]
        self.assertEqual(m["ticket"], "1 2")
        self.assertNotIn("\n", m["reason"] + m["ticket"])
        self.assertNotIn("\x00", m["reason"])
        self.assertTrue(m["reason"].startswith("sweep flag intake (a) at stage 1: line1 line2 zzz"))
        self.assertLessEqual(len(m["reason"]), len("sweep flag intake (a) at stage 1: ") + 300)
        msgs, nc = sweep_flags.messages(report(2, 1), {"101": {}}, {})
        self.assertEqual([(m["to"], m["key"]) for m in msgs], [(None, "sweep-branch")])
        msgs, _ = sweep_flags.messages(report(2, 1), {}, {})
        self.assertEqual(len(msgs), 1)
        self.assertIsNone(msgs[0]["to"])
        for mm in msgs:
            self.assertTrue(mm["reason"].strip() and mm["ticket"].strip())


class Hostile(unittest.TestCase):
    def test_bad_shapes_are_not_checked_lines_never_a_traceback(self):
        good = report(2, 5)
        for rep, rows, data in [(None, ROWS, {}), ([], ROWS, {}), (good, None, {}), (good, [], {}), (good, ROWS, None), (good, ROWS, [])]:
            msgs, nc = sweep_flags.messages(rep, rows, data)
            self.assertEqual(msgs, [])
            self.assertEqual(len(nc), 1)
            self.assertTrue(nc[0].startswith("NOT CHECKED"))
        bad_items = [None, 5, {"ticket": "1", "result": "fail"}, {"ticket": "1", "result": "fail", "rung": {}}, {"ticket": "1", "result": "fail", "stage": 1, "hour": 0, "rung": {"stage": 1, "hour": 0, "action": None}}]
        msgs, nc = sweep_flags.messages({"items": bad_items}, ROWS, {})
        self.assertEqual(msgs, [])
        self.assertGreaterEqual(len(nc), 4)
        self.assertTrue(all(x.startswith("NOT CHECKED") for x in nc))
        for why in (5, None, ["a"]):
            fl = [{"flag": "a", "why": why}]
            msgs, nc = sweep_flags.messages(report(1, 3, data={"flags": fl}), ROWS, {"101": {"flags": fl}})
            self.assertEqual(msgs, [])
            self.assertTrue(nc and nc[0].startswith("NOT CHECKED"))
        big = {"items": [good["items"][0]] * 100000}
        msgs, nc = sweep_flags.messages(big, ROWS, {})
        self.assertEqual(len(msgs), 200000)
        deep = x = []
        for _ in range(5000):
            x.append([])
            x = x[0]
        for rep in ({"items": deep}, {"items": [deep]}, {"items": [{"rung": deep, "result": "fail"}]}):
            msgs, nc = sweep_flags.messages(rep, deep, deep)
            self.assertEqual(msgs, [])
        self.assertTrue(nc)

    def test_keyboard_interrupt_propagates(self):
        class Boom(dict):
            def get(self, *a):
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            sweep_flags.messages({"items": [Boom(result="fail")]}, ROWS, {})


if __name__ == "__main__":
    unittest.main()
