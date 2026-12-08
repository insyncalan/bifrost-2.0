"""Row 2064 part A (goal G11): the cut goes live only after 1 clean dry run kept as a file (live_gate.CUT_NEED; the 3 stay for release_exec) (engine/bifrost/live_gate.py, tools/cut_run.py). Nothing here runs the real cut, calls GitHub or sends a message: the cut command, the Dum-E reader and the senders are fakes."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import cut_run  # noqa: E402
import daily_cut  # noqa: E402
import test_g11_cut_run as base  # noqa: E402
from bifrost import live_gate  # noqa: E402

SLOTS = ("2026-11-30-12", "2026-12-01-00", "2026-12-01-12")
NOW_S = base.NOW.timestamp()
REFUSED = "NOT CHECKED: cut live refused, %d of 1 clean dry run kept"


def rec(slot, clean=True, **kw):
    d = {"slot": slot, "when": slot + ":00", "exit": 0 if clean else 1, "state": "cut" if clean else "not_checked", "alert": "no" if clean else "sent", "clean": clean}
    d.update(kw)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.state = self.d.name
        self.addCleanup(self.d.cleanup)
        self.dry = os.path.join(self.state, "cut-dry")
        self.lines = []
        p = mock.patch.object(daily_cut, "alert_jarvis", mock.Mock(side_effect=AssertionError("real alert in a test")))
        p.start()
        self.addCleanup(p.stop)

    def put(self, name, obj, raw=None):
        os.makedirs(self.dry, exist_ok=True)
        with open(os.path.join(self.dry, name + ".json"), "w") as f:
            f.write(raw if raw is not None else json.dumps(obj))

    def seed(self, slots=SLOTS):
        for s in slots:
            self.put(s, rec(s))

    def touch(self, name):
        with open(os.path.join(self.state, name), "w") as f:
            f.write("x")

    def go(self, text=base.CUT_TXT, rc=0, reader=None, extra=(), now=base.NOW):
        run = base.run_of(rc, text)
        clock = base.Clock()
        alerts = []
        code = cut_run.main(["--state", self.state, "--macos-workflow", "macOS smoke", *extra], run=run, reader=reader or base.Reader([base.wf("Tests"), base.wf("macOS smoke")]),
                            alert=lambda why: alerts.append(why) or {"status": "sent"}, now=now, out=self.lines.append, sleep=clock.sleep, clock=clock.now,
                            slot_alert=lambda why, slot, kind: {"status": "sent"})
        return code, run, alerts

    def records(self):
        try:
            return sorted(os.listdir(self.dry))
        except OSError:
            return []


class DryRecord(Base):
    def test_a_dry_run_writes_one_record_and_an_apply_run_none(self):
        code, _, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(self.records(), ["2026-12-02-00.json"])
        with open(os.path.join(self.dry, "2026-12-02-00.json")) as f:
            r = json.load(f)
        self.assertEqual(r, {"slot": "2026-12-02-00", "when": "2026-12-02T00:00:07+04:00", "exit": 0, "state": "cut", "alert": "no", "clean": True})
        with mock.patch.object(cut_run.os, "replace", wraps=os.replace) as rep:
            self.go()
        self.assertEqual([c for c in rep.call_args_list if "cut-dry" in c[0][1]][0][0][0].endswith(".tmp"), True)      # temp file, then rename
        self.assertEqual(self.records(), ["2026-12-02-00.json"])                                                       # a rerun of the slot keeps ONE record
        self.seed()
        self.touch("cut.apply")
        before = self.records()
        code, run, _ = self.go(now=base.NOW.replace(day=3))
        self.assertEqual(code, 0)
        self.assertIn("--apply", run.calls[0])
        self.assertEqual(self.records(), before)                                                                       # an apply run writes none

    def test_not_clean_runs_are_recorded_not_clean(self):
        cases = (("garbage", 0), (base.CUT_TXT.replace("dry run: nothing created.", "NOT DONE: switch off"), 0), (base.CUT_TXT, 1))
        for i, (text, rc) in enumerate(cases):
            self.go(text=text, rc=rc, now=base.NOW.replace(day=10 + i))
        for i in range(3):
            with open(os.path.join(self.dry, "2026-12-%02d-00.json" % (10 + i))) as f:
                self.assertIs(json.load(f)["clean"], False)
        self.go(text=base.SKIP_TXT, now=base.NOW.replace(day=20))
        with open(os.path.join(self.dry, "2026-12-20-00.json")) as f:
            r = json.load(f)
        self.assertEqual((r["state"], r["clean"]), ("skip", True))


class CutLive(Base):
    def test_apply_file_without_one_clean_dry_run_is_refused(self):
        self.touch("cut.apply")
        for have in range(1):
            code, run, alerts = self.go()
            self.assertEqual(code, 2)
            self.assertEqual(self.lines, [REFUSED % have])
            self.assertEqual((run.calls, alerts), ([], []))                                  # nothing run, nothing sent
            self.assertEqual(sorted(os.listdir(self.state)), sorted(["cut.apply"] + (["cut-dry"] if have else [])))   # no cut file, no marker, no record
            self.lines.clear()
            self.put(SLOTS[have], rec(SLOTS[have]))
        code, run, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--state", self.state, "--apply", "--min", "1"])
        self.assertTrue(os.path.isfile(os.path.join(self.state, "cut.json")))

    def test_a_clean_record_older_than_72_hours_does_not_count(self):      # PM ruling 16:25 (row 2064 open question 4): the newest clean record (one slot is enough since 06-12) must be at most 72 h old at the run
        self.touch("cut.apply")
        old = "2026-11-29-12"
        for slot in (old, "2026-12-01-00", "2026-12-01-12"):
            self.put(slot, rec(slot))
        late = base.NOW + datetime.timedelta(hours=61)                           # a run 61 h after NOW: the newest slot is 73 h old, the older ones more
        code, run, alerts = self.go(now=late)
        self.assertEqual(code, 2)
        self.assertEqual(self.lines, [REFUSED % 0])                              # the newest is outside 72 h, so none counts
        self.assertEqual((run.calls, alerts), ([], []))
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
        self.lines.clear()
        code, run, _ = self.go(now=base.NOW)                                     # at NOW the newest is 12 h old: inside 72 h
        self.assertEqual(code, 0)

    def test_without_the_apply_file_no_record_is_needed(self):
        code, run, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(len(run.calls), 1)
        self.assertTrue(self.lines[0].startswith("CUT RUN dry:"))


class Count(Base):
    def n(self):
        return live_gate.count_clean(self.dry, NOW_S)

    def test_only_three_newest_distinct_slots_all_clean_count(self):
        self.assertEqual(self.n(), 0)                                                         # no folder
        self.seed()
        self.assertEqual(self.n(), 3)
        self.put("2026-11-29-12", rec("2026-11-29-12", clean=False))                         # older and not clean: outside the newest 3
        self.assertEqual(self.n(), 3)

    def slot_epoch(self, slot):
        d = base.NOW.replace(year=int(slot[:4]), month=int(slot[5:7]), day=int(slot[8:10]), hour=int(slot[11:13]), minute=0, second=0, microsecond=0)
        return d.timestamp()

    def test_a_record_exactly_72_hours_old_counts_and_one_second_more_does_not(self):
        slots = ("2026-11-29-12", "2026-11-30-00", "2026-11-30-12")
        self.seed(slots)
        t = self.slot_epoch(slots[0]) + live_gate.MAX_AGE
        self.assertEqual(live_gate.MAX_AGE, 72 * 3600)
        self.assertEqual(live_gate.count_clean(self.dry, t), 3)
        self.assertEqual(live_gate.count_clean(self.dry, t + 1), 2)                           # the oldest is too old: what is clean before it (newer) counts
        self.assertEqual(live_gate.count_clean(self.dry, self.slot_epoch(slots[2]) + 72 * 3600 + 1), 0)   # all three too old

    def test_a_too_old_record_in_the_middle_resets_the_count(self):
        self.put("2026-11-20-00", rec("2026-11-20-00"))
        self.put("2026-12-01-00", rec("2026-12-01-00"))
        self.put("2026-12-01-12", rec("2026-12-01-12"))
        self.assertEqual(self.n(), 2)

    def test_a_future_slot_is_not_clean(self):
        self.seed(SLOTS[:2])
        self.put("2026-12-02-12", rec("2026-12-02-12"))                                       # after NOW
        self.assertEqual(self.n(), 0)
        self.put("2026-12-02-12", rec("2026-12-02-12"))
        self.assertEqual(live_gate.count_clean(self.dry, self.slot_epoch("2026-12-02-12")), 3)   # the slot start itself is not the future

    def test_an_unparseable_slot_is_not_clean(self):
        self.seed(SLOTS[:2])
        for bad in ("s", "2026-12-02", "2026-12-02-xx", "2026-13-01-00", "2026-12-01-25", "2026-12-01-12-00", " 2026-12-01-12"):
            self.put("2026-12-02-00", rec(bad))
            self.assertEqual(self.n(), 0, bad)

    def test_fresh_slots_count_three(self):
        self.seed(("2026-12-01-00", "2026-12-01-12", "2026-12-02-00"))
        self.assertEqual(self.n(), 3)

    def test_the_slot_time_is_read_in_the_tool_zone(self):
        t = datetime.datetime(2026, 12, 1, 12, tzinfo=cut_run.DUBAI).timestamp()
        self.assertEqual(live_gate.slot_time("2026-12-01-12"), t)
        self.assertEqual(live_gate.slot_time(cut_run.slot_of(base.NOW)), datetime.datetime(2026, 12, 2, 0, tzinfo=cut_run.DUBAI).timestamp())

    def test_the_gate_uses_the_clock_of_the_run(self):
        self.seed()
        self.touch("cut.apply")
        code, run, _ = self.go(now=base.NOW + datetime.timedelta(days=3))                     # the newest SLOT is now 84 h old: 0 of 3
        self.assertEqual((code, self.lines), (2, [REFUSED % 0]))

    def test_two_clean_count_two(self):
        self.seed(SLOTS[:2])
        self.assertEqual(self.n(), 2)

    def test_a_clean_one_older_than_a_not_clean_one_counts_zero(self):
        self.put(SLOTS[0], rec(SLOTS[0]))
        self.put(SLOTS[1], rec(SLOTS[1]))
        self.put(SLOTS[2], rec(SLOTS[2], clean=False))
        self.assertEqual(self.n(), 0)

    def test_a_not_clean_record_in_the_newest_three_resets_the_count(self):
        self.put(SLOTS[0], rec(SLOTS[0]))
        self.put(SLOTS[1], rec(SLOTS[1], clean=False))
        self.put(SLOTS[2], rec(SLOTS[2]))
        self.assertEqual(self.n(), 1)

    def test_two_records_of_the_same_slot_cannot_both_exist(self):
        self.put("a-2026-12-01-12", rec("2026-12-01-12"))             # the name is not the slot: not clean, so nothing counts twice
        self.put("b-2026-12-01-12", rec("2026-12-01-12"))
        self.put("c-2026-12-01-12", rec("2026-12-01-12"))
        self.assertEqual(self.n(), 0)

    def test_a_record_that_is_not_a_json_object_is_not_clean(self):
        for raw in ("[1]", "null", "\"x\"", "{not json", "", json.dumps(rec("s", clean="yes")), json.dumps(rec("s", exit=1)), json.dumps({"clean": True})):
            self.setUp()
            self.put(SLOTS[0], None, raw=json.dumps(rec(SLOTS[0])))
            self.put(SLOTS[1], None, raw=json.dumps(rec(SLOTS[1])))
            self.put(SLOTS[2], None, raw=raw)
            self.assertEqual(self.n(), 0, raw)

    def test_a_symlink_is_not_clean(self):
        self.seed(SLOTS[:2])
        real = os.path.join(self.state, "real.json")
        with open(real, "w") as f:
            json.dump(rec(SLOTS[2]), f)
        os.symlink(real, os.path.join(self.dry, SLOTS[2] + ".json"))
        self.assertEqual(self.n(), 0)

    def test_a_file_over_64_kb_is_not_clean(self):
        self.seed(SLOTS[:2])
        self.put(SLOTS[2], rec(SLOTS[2], pad="x" * 65536))
        self.assertEqual(self.n(), 0)
        self.put(SLOTS[2], rec(SLOTS[2], pad="x" * 60000))
        self.assertEqual(self.n(), 3)

    def test_an_exit_that_is_not_the_int_zero_is_not_clean(self):
        self.seed(SLOTS[:2])
        for bad in (False, 0.0, "0", None, [0]):
            self.put(SLOTS[2], rec(SLOTS[2], exit=bad))
            self.assertEqual(self.n(), 0, repr(bad))
        self.put(SLOTS[2], rec(SLOTS[2], exit=0))
        self.assertEqual(self.n(), 3)

    def test_a_clean_that_is_not_true_is_not_clean(self):
        self.seed(SLOTS[:2])
        for bad in (1, 1.0, "true", [True]):
            self.put(SLOTS[2], rec(SLOTS[2], clean=bad))
            self.assertEqual(self.n(), 0, repr(bad))

    def test_deeply_nested_json_is_not_clean_and_raises_nothing(self):
        self.seed(SLOTS[:2])
        for raw in ("[" * 30000, "[" * 30000 + "]" * 30000, '{"a":' * 9000 + "1" + "}" * 9000):
            self.assertLess(len(raw), 64 * 1024)
            self.put(SLOTS[2], None, raw=raw)
            self.assertEqual(self.n(), 0)

    def test_a_slot_with_non_ascii_digits_is_not_a_slot(self):
        arabic = "\u0662\u0660\u0662\u0666-\u0661\u0662-\u0660\u0661-\u0661\u0662"      # 2026-12-01-12 in Arabic-Indic digits
        self.assertIsNone(live_gate.slot_time(arabic))
        self.assertIsNotNone(live_gate.slot_time("2026-12-01-12"))
        self.seed(SLOTS[:2])
        self.put(arabic, rec(arabic))
        self.assertEqual(self.n(), 0)

    def test_the_file_name_must_equal_the_slot_of_the_record(self):
        self.seed(SLOTS[:2])
        self.put("2026-12-02-00", rec(SLOTS[2]))                      # mislabelled: the name says another slot than the record
        self.assertEqual(self.n(), 0)
        self.put("zz-" + SLOTS[2], rec(SLOTS[2]))
        self.assertEqual(self.n(), 0)
        os.unlink(os.path.join(self.dry, "2026-12-02-00.json"))
        os.unlink(os.path.join(self.dry, "zz-" + SLOTS[2] + ".json"))
        self.put(SLOTS[2], rec(SLOTS[2]))
        self.assertEqual(self.n(), 3)

    def test_a_symlinked_record_folder_counts_zero(self):
        self.seed()
        self.assertEqual(self.n(), 3)
        real = os.path.join(self.state, "real-dry")
        os.rename(self.dry, real)
        os.symlink(real, self.dry)
        self.assertEqual(self.n(), 0)

    def test_temp_files_and_other_names_are_ignored(self):
        self.seed()
        for name in ("zzz.json.tmp", "zzz.txt"):
            with open(os.path.join(self.dry, name), "w") as f:
                f.write(json.dumps(rec("zzz", clean=False)))
        self.assertEqual(self.n(), 3)


class Gates(Base):
    def test_a_failed_ubuntu_gate_gives_one_not_checked_line_and_no_cut_file(self):
        self.seed()
        self.touch("cut.apply")
        for reader in (base.SeqReader([[base.wf("Tests", status="queued", conclusion=None)]]), base.Reader(fail=True)):
            self.lines.clear()
            code, run, alerts = self.go(reader=reader, extra=("--poll", "100", "--wait", "300"))
            self.assertEqual(code, 2)
            self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))
            cut_lines = [x for x in self.lines if x.startswith("CUT RUN")]
            self.assertEqual(len(cut_lines), 1)
            self.assertIn("NOT DONE", cut_lines[0])
            self.assertIn("NOT CHECKED", cut_lines[0])
            self.assertEqual(len(alerts), 1)
            self.assertEqual(len(self.records()), 3)                                          # an apply run writes no record


class DecideOnce(Base):
    def test_a_cut_apply_that_appears_between_the_gate_and_the_command_stays_dry(self):
        real = os.path.exists
        seen = []

        def flaky(path):
            if os.path.basename(str(path)) == "cut.apply":
                seen.append(path)
                return len(seen) > 1                                                 # absent at the first read, present at every later one
            return real(path)
        with mock.patch.object(cut_run.os.path, "exists", flaky):
            code, run, _ = self.go()
        self.assertEqual(len(run.calls), 1)
        self.assertNotIn("--apply", run.calls[0])                                    # the gate saw no cut.apply, so the run is dry
        self.assertEqual(len(seen), 1)                                               # cut.apply is read once per run

    def test_a_cut_apply_removed_inside_the_run_still_runs_live_on_that_one_read(self):
        self.touch("cut.apply")
        seen = []

        def run(argv):
            os.remove(os.path.join(self.state, "cut.apply"))                         # removed after the gate read, while the cut runs
            seen.append(argv)
            return 0, base.CUT_TXT + "\n"
        clock = base.Clock()
        with mock.patch.object(cut_run.live_gate, "count_clean", return_value=3) as gate:
            code = cut_run.main(["--state", self.state, "--macos-workflow", "macOS smoke"], run=run, reader=base.Reader([base.wf("Tests"), base.wf("macOS smoke")]),
                                alert=lambda why: {"status": "sent"}, now=base.NOW, out=self.lines.append, sleep=clock.sleep, clock=clock.now,
                                slot_alert=lambda why, slot, kind: {"status": "sent"})
        self.assertEqual(gate.call_count, 1)                                         # the gate was asked once
        self.assertIn("--apply", seen[0])                                            # and the command follows the same read
        self.assertEqual(code, 0)
        self.assertTrue(os.path.exists(os.path.join(self.state, "cut.json")))
        self.assertEqual(self.records(), [])                                         # no dry record for a live run


class Threshold(Base):
    def test_default_minimum_is_one(self):
        code, run, _ = self.go()
        self.assertEqual(run.calls[0][1:], [cut_run.DAILY_CUT, "--no-send", "--state", self.state, "--min", "1"])
        self.assertIn("state=cut", self.lines[0])
        one = base.CUT_TXT.replace("2 user-visible: #7, #9", "1 user-visible: #7")
        self.lines.clear()
        self.go(text=one, now=base.NOW.replace(day=3))
        self.assertIn("state=cut", self.lines[0])                                            # one user-visible item is not skipped


if __name__ == "__main__":
    unittest.main()
