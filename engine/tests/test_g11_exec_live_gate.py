"""Row 2064 part B (goal G11): release_exec goes live only after 3 clean dry runs kept as files (engine/bifrost/live_gate.py, tools/release_exec.py), and the publish gate pins. Nothing here calls GitHub or Dum-E: the reader, the assets check and the writer are fakes."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_g11_v1_release_exec_publish as base  # noqa: E402
from bifrost import live_gate, release_driver  # noqa: E402
from bifrost import release_exec as rx  # noqa: E402

NOW = 1_800_000_000
REFUSED = "NOT CHECKED: release-exec live refused, %d of 3 clean dry runs kept"
TAG = base.TAG


def rec(ts, clean=True):
    return {"when": ts, "exit": 0 if clean else 2, "clean": clean}


class Exec(base.Base):
    def dry_dir(self):
        return self.p("release-exec-dry")

    def put_dry(self, ts, obj=None, raw=None):
        os.makedirs(self.dry_dir(), exist_ok=True)
        with open(os.path.join(self.dry_dir(), "%010d.json" % ts), "w") as f:
            f.write(raw if raw is not None else json.dumps(rec(ts) if obj is None else obj))

    def seed_dry(self, n=3):
        for i in range(n):
            self.put_dry(i + 1)

    def records(self):
        d = self.dry_dir()
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def tree(self):
        return sorted((r, n) for r, _, ns in os.walk(self.d) for n in ns)


class DryRecord(Exec):
    def test_a_clean_dry_run_writes_one_record_and_an_apply_run_none(self):
        self.setup_live(apply=False)
        rc, out, _, _, w = self.run_tool(())
        self.assertEqual(rc, 0)
        self.assertTrue(out[-1].endswith("mode=dry"))
        self.assertEqual(self.records(), ["0000000005.json"])
        r = json.load(open(os.path.join(self.dry_dir(), "0000000005.json")))
        self.assertEqual(r, {"when": 5, "exit": 0, "clean": True})
        self.assertEqual([n for n in os.listdir(self.dry_dir()) if not n.endswith(".json")], [])      # temp then rename: no temp left
        self.seed_dry(3)
        self.put("release-exec.apply", "")
        before = self.records()
        rc, out, _, _, w = self.run_tool()
        self.assertTrue(out[-1].endswith("mode=apply"))
        self.assertEqual(self.records(), before)                                                      # an apply run writes none

    def test_a_run_asked_to_apply_that_stays_dry_writes_no_record(self):
        self.setup_live(apply=False)
        rc, out, _, _, _ = self.run_tool(("--apply", "--requester", "r1"))      # the apply file is absent: dry, and no record
        self.assertEqual(rc, 0)
        self.assertIn("release-exec: apply file absent, dry", out)
        self.assertTrue(out[-1].endswith("mode=dry"))
        self.assertEqual(self.records(), [])
        self.put("release-exec.apply", "")
        self.put("release-exec.off", "")                                         # the kill switch is set: dry, and no record
        rc, out, _, _, _ = self.run_tool(("--apply", "--requester", "r1"))
        self.assertIn("release-exec: kill switch set, dry", out)
        self.assertEqual(self.records(), [])

    def test_a_dry_run_with_a_failure_or_no_check_writes_no_record(self):
        self.setup_live(apply=False)
        self.put("release-send.jsonl", "not json\n")
        rc, out, _, _, _ = self.run_tool(())
        self.assertEqual(rc, 2)
        self.assertEqual(self.records(), [])
        os.unlink(self.p("release-send.jsonl"))
        rc, out, _, _, _ = self.run_tool(())                          # no send file: nothing was checked
        self.assertEqual((rc, out), (0, ["release-exec: no send file, nothing to do"]))
        self.assertEqual(self.records(), [])
    def test_an_empty_or_step_less_send_file_writes_no_record(self):
        self.setup_live(apply=False)
        self.put("release-send.jsonl", "")
        rc, out, _, _, _ = self.run_tool(())
        self.assertEqual(rc, 0)
        self.assertTrue(out[-1].startswith("release-exec run requests=0 steps=0 "), out)
        self.assertEqual(self.records(), [])


class Count(Exec):
    def test_the_rules_of_part_a_count_the_exec_records(self):
        self.seed_dry(3)
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 3)
        self.put_dry(4, rec(4, clean=False))                          # a not clean record in the newest 3 resets the count
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 0)
        self.put_dry(4)
        self.put_dry(5, raw="[1]")                                    # not an object
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 0)
        self.put_dry(5)
        os.unlink(os.path.join(self.dry_dir(), "%010d.json" % 5))
        os.symlink(os.path.join(self.dry_dir(), "%010d.json" % 4), os.path.join(self.dry_dir(), "%010d.json" % 5))
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 0)
        os.unlink(os.path.join(self.dry_dir(), "%010d.json" % 5))
        self.put_dry(5, raw=json.dumps(dict(rec(5), pad="x" * 70000)))
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 0)
        os.unlink(os.path.join(self.dry_dir(), "%010d.json" % 5))
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 3)


class Age(Exec):
    def n(self, now=NOW):
        return live_gate.count_clean_files(self.dry_dir(), now)

    def test_exactly_72_hours_old_counts_and_one_second_more_does_not(self):
        old = NOW - live_gate.MAX_AGE
        self.assertEqual(live_gate.MAX_AGE, 72 * 3600)
        for ts in (old, NOW - 100, NOW - 50):
            self.put_dry(ts)
        self.assertEqual(self.n(), 3)
        self.assertEqual(self.n(NOW + 1), 2)                          # the oldest is too old: what is clean before it (newer) counts
        self.assertEqual(self.n(NOW - 50 + live_gate.MAX_AGE + 1), 0)       # the newest is too old too: all three

    def test_a_too_old_record_in_the_middle_resets_the_count(self):
        self.put_dry(NOW - 300000)
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        self.assertEqual(self.n(), 2)

    def test_a_future_record_is_not_clean(self):
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        self.put_dry(NOW + 1)
        self.assertEqual(self.n(), 0)
        self.assertEqual(self.n(NOW + 1), 3)                          # the record time itself is not the future

    def test_the_name_and_the_when_must_agree_and_be_integers(self):
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        for raw in (json.dumps(rec(NOW - 40, True) | {"when": NOW - 41}), json.dumps(rec(NOW - 40) | {"when": str(NOW - 40)}), json.dumps(rec(NOW - 40) | {"when": True}),
                    json.dumps({"exit": 0, "clean": True}), json.dumps(rec(NOW - 40) | {"when": float(NOW - 40) + 0.5})):
            self.put_dry(NOW - 40, raw=raw)
            self.assertEqual(self.n(), 0, raw)
        self.put_dry(NOW - 40)
        self.assertEqual(self.n(), 3)

    def test_a_name_that_is_not_digits_is_not_clean(self):
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        with open(os.path.join(self.dry_dir(), "zzz.json"), "w") as f:
            json.dump(rec(NOW - 40), f)
        self.assertEqual(self.n(), 0)

    def test_an_exit_that_is_not_the_int_zero_is_not_clean(self):
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        for bad in (False, 0.0, "0", None):
            self.put_dry(NOW - 40, rec(NOW - 40) | {"exit": bad})
            self.assertEqual(self.n(), 0, repr(bad))
        self.put_dry(NOW - 40, rec(NOW - 40) | {"clean": 1})
        self.assertEqual(self.n(), 0)

    def test_deeply_nested_json_is_not_clean_and_raises_nothing(self):
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        for raw in ("[" * 30000, "[" * 30000 + "]" * 30000, '{"a":' * 9000 + "1" + "}" * 9000):
            self.assertLess(len(raw), 64 * 1024)
            self.put_dry(NOW - 40, raw=raw)
            self.assertEqual(self.n(), 0)

    def test_a_leading_zero_alias_name_is_not_clean(self):
        self.put_dry(NOW - 100)
        self.put_dry(NOW - 50)
        with open(os.path.join(self.dry_dir(), "00%d.json" % (NOW - 40)), "w") as f:      # 12 digits: the same integer as the record, another name
            json.dump(rec(NOW - 40), f)
        self.assertEqual(self.n(), 2)                                 # the alias sorts last, is not clean and is not counted as a third slot
        self.assertEqual(live_gate.file_time("00%d.json" % (NOW - 40), rec(NOW - 40)), None)
        self.assertEqual(live_gate.file_time("%010d.json" % (NOW - 40), rec(NOW - 40)), NOW - 40)

    def test_a_symlinked_record_folder_counts_zero(self):
        self.seed_dry(3)
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 3)
        real = self.p("real-dry")
        os.rename(self.dry_dir(), real)
        os.symlink(real, self.dry_dir())
        self.assertEqual(live_gate.count_clean_files(self.dry_dir(), 5), 0)

    def test_the_gate_uses_the_clock_of_the_run(self):
        self.setup_live()
        for ts in (1, 2, 3):
            self.put_dry(ts)
        rc, out, _, _, w = self.run_tool()                            # the test clock is 5: the records are 2-4 seconds old
        self.assertTrue(out[-1].endswith("mode=apply"))
        for ts in (1, 2, 3):
            os.unlink(os.path.join(self.dry_dir(), "%010d.json" % ts))
        for ts in (1, 2, 3):
            self.put_dry(ts + 5 * 86400)                              # after the clock: the future
        rc, out, _, _, w = self.run_tool()
        self.assertEqual((rc, out, w.calls), (2, [REFUSED % 0], []))


class ExecLive(Exec):
    def test_apply_file_without_three_clean_dry_runs_writes_nothing(self):
        for n in (0, 1, 2):
            self.setup_live()
            for name in os.listdir(self.d):
                if name == "release-exec-dry":
                    for f in os.listdir(self.dry_dir()):
                        os.unlink(os.path.join(self.dry_dir(), f))
            self.seed_dry(n)
            before = self.tree()
            rc, out, rd, asts, w = self.run_tool()
            self.assertEqual((rc, out), (2, [REFUSED % n]))
            self.assertEqual((w.calls, rd.calls, asts.calls), ([], [], []))
            self.assertEqual(self.tree(), before)
        self.put_dry(2, rec(2, clean=False))                          # newest is clean, the next one is not: 1 of 3
        self.put_dry(4)                                                # 4 is within 72 h of the test clock (5); a record after 5 would be the future
        rc, out, _, _, w = self.run_tool()
        self.assertEqual((rc, out, w.calls), (2, [REFUSED % 1], []))

    def test_three_clean_dry_runs_let_it_run_and_kill_switch_and_go_file_stay_first(self):
        self.setup_live()
        self.seed_dry(3)
        rc, out, _, _, w = self.run_tool()
        self.assertTrue(out[-1].endswith("mode=apply"))
        self.assertEqual(len(w.calls), 2)
        os.unlink(self.p("release-exec.json"))
        self.put("release-exec.off", "")                              # the kill switch is read first: dry, no refusal line
        rc, out, _, _, w = self.run_tool()
        self.assertIn("release-exec: kill switch set, dry", out)
        self.assertFalse(any("refused" in x for x in out))
        os.unlink(self.p("release-exec.off"))
        os.unlink(self.p("release-exec.%s.go" % TAG))                 # no go file: no write, with 3 clean records
        rc, out, _, _, w = self.run_tool()
        self.assertEqual(w.calls, [])
        self.assertFalse(any("refused" in x for x in out))
        self.put("release-send.jsonl", "")
        self.assertEqual(self.run_tool(("--apply",))[:2], (2, ["NOT CHECKED: --apply needs --requester"]))

    def test_the_rollback_is_not_behind_the_dry_run_gate(self):
        self.setup_live()                                             # apply file and go file, no dry record at all
        self.put("release-exec.json", {"%s:draft" % TAG: {"at": 1, "ref": "77"}})
        rc, out, _, _, w = self.run_tool(("--apply", "--requester", "r1", "--delete-draft", TAG), writer=base.Writer({"status": "done"}))
        self.assertFalse(any("live refused" in x for x in out), out)
        self.assertEqual(w.calls, [("delete_draft", {"tag": TAG, "id": "77"}, "release_exec:draft_delete:%s:77" % TAG)])
        self.assertEqual(rc, 0)


class Gates(unittest.TestCase):
    TK = {"1": {"stage": 5, "merge_sha": "c" * 40}}

    def drive(self, ubuntu="pass", macos="pass", gathered=True):
        cut = {"tag": "v2.0.1", "ubuntu": ubuntu, "macos": macos, "published": False}
        chk = {"released": ["1"], "not_in_tag": [], "not_checked": [], "notes": [], "events": []} if gathered else None
        return release_driver.drive_release(self.TK, cut, chk)

    def test_publish_needs_a_passing_gate_and_the_tool_never_publishes(self):
        self.assertEqual(self.drive()["publish"], {"tag": "v2.0.1"})
        for u in ("fail", "not run", None, "pending"):
            self.assertIsNone(self.drive(ubuntu=u)["publish"], u)
        self.assertIsNone(self.drive(gathered=False)["publish"])                       # in-tag check not gathered
        for m in ("fail", "not run", None):
            rep = self.drive(macos=m)
            self.assertEqual(rep["publish"], {"tag": "v2.0.1"})                        # macOS never blocks
            self.assertEqual(len(rep["filings"]), 1)                                  # it is filed
        self.assertEqual(self.drive()["filings"], [])
        written = []
        release_driver.drive_release(self.TK, {"tag": "v2.0.1", "ubuntu": "pass", "macos": "fail", "published": False},
                                     {"released": ["1"], "not_in_tag": [], "not_checked": [], "notes": [], "events": []}, live=True, write=written.append)
        self.assertEqual([x["kind"] for x in written].count("publish"), 1)
        self.assertIsNone(rx.OPS["publish"])                                          # release_exec has no publish op
        self.assertNotIn(None, {v for v in rx.OPS.values() if v})


class Never(Exec):
    def test_release_exec_sends_no_publish_with_or_without_a_go_file(self):
        for go in (True, False):
            for name in os.listdir(self.d):
                p = self.p(name)
                if os.path.isfile(p):
                    os.unlink(p)
            self.setup_live(go=go)
            self.seed_dry(3)
            rc, out, _, _, w = self.run_tool(writer=base.Writer(base.DONE))
            self.assertEqual(out.count("release-exec %s step 10 publish held: %s" % (TAG, base.REFUSE)), 1)
            self.assertTrue({c[0] for c in w.calls} <= {"git.ref.create", "create_draft"})


if __name__ == "__main__":
    unittest.main()
