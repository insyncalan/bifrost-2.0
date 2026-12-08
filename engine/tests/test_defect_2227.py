"""Row 2227: the macOS shard filer (tools/macos_shard_filer.py). Fakes only: no gh call, no live cut, no workflow."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import macos_shard_filer as f  # noqa: E402
import cut_run  # noqa: E402

FILER = os.path.join(ROOT, "tools", "macos_shard_filer.py")


def job(name, status="completed", conclusion="success"):
    return {"id": 1, "name": name, "status": status, "conclusion": conclusion}


JOBS3 = [job("macos (shard 1/3)"), job("macos (shard 2/3)", conclusion="failure"), job("macos (shard 3/3)", status="queued", conclusion=None)]
LOG = "FAIL: test_a (mod_x.TestX)\nERROR: test_b (mod_y.TestY)\n"


def snap(d):
    res = {}
    for n in os.listdir(d):
        with open(os.path.join(d, n)) as fh:
            res[n] = fh.read()
    return res


class Reader:
    def __init__(self, jobs):
        self.jobs = jobs

    def read(self, op, target, payload):
        return {"run": 1, "jobs": self.jobs}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, n):
        self.t += n


class T(unittest.TestCase):
    def test_the_shard_result_maps_unknown_states_to_not_run(self):
        jobs = [job("macos 1/5"), job("macos 2/5", conclusion="failure"), job("macos 3/5", conclusion="timed_out"),
                job("macos 4/5", status="completed", conclusion="skipped"), job("macos 5/5", status="mystery", conclusion=7)]
        got = {s["i"]: s["state"] for s in f.shard_states(jobs)}
        self.assertEqual(got, {1: "pass", 2: "fail", 3: "not run", 4: "not run", 5: "not run"})
        self.assertEqual([(x["i"], x["n"], x["state"]) for x in f.shard_states(None)], [(0, 0, "not run")])   # an unreadable read: filed as not run, never a pass
        self.assertEqual(f.shard_states(jobs[:1] + [job("macos 1/5", status="queued", conclusion=None)])[0]["state"], f.PENDING)

    def test_one_tech_debt_draft_per_failed_or_not_run_shard_and_no_gh_call(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("gh")), mock.patch.object(subprocess, "Popen", side_effect=AssertionError("gh")):
            shards = f.settle(f.shard_states(JOBS3), 5)
            ds = f.drafts_for(shards, "v1.3.5", "123", LOG)
        self.assertEqual(len(shards), 3)
        self.assertEqual([d["shard"] for d in ds], ["2/3", "3/3"])
        self.assertEqual(ds[0]["title"], "Tech Debt: macOS shard 2/3 failed or not run in cut v1.3.5")
        self.assertIn("mod_x.TestX.test_a", ds[0]["body"])
        self.assertIn("Run id: 123", ds[0]["body"])
        self.assertIn("NOT CHECKED", ds[1]["body"])          # the not-run shard has no log
        with open(FILER) as fh:
            src = fh.read()
        self.assertNotIn("subprocess", src)

    def test_the_filer_is_idempotent_and_a_failed_write_keeps_old_state(self):
        with tempfile.TemporaryDirectory() as d:
            ds = f.drafts_for(f.settle(f.shard_states(JOBS3), 5), "v1.3.5", "123", LOG)
            self.assertEqual(len(f.write_drafts(ds, d)), 2)
            before = snap(d)
            self.assertEqual(f.write_drafts(ds, d), [])
            self.assertEqual(snap(d), before)
            more = f.drafts_for(f.settle(f.shard_states([job("macos 1/3", conclusion="failure")]), 5), "v1.3.6", "124", LOG)
            real = os.replace
            calls = []

            def boom(a, b):
                calls.append(a)
                if len(calls) == 2:
                    raise OSError("disk")
                return real(a, b)
            with mock.patch.object(os, "replace", boom):
                with self.assertRaises(OSError):
                    f.write_drafts(more, d)
            self.assertEqual(snap(d), before)

    def test_a_macos_failure_never_blocks_the_cut(self):
        class R:
            def __init__(self, macos):
                self.macos = macos

            def read(self, op, target, payload):
                if op == "run.list":
                    return {"runs": [{"id": 777, "name": "Tests", "status": "completed", "conclusion": "success", "created_at": "2026-12-01"}]}
                return {"run": 777, "jobs": [job("ubuntu 1/1")] + self.macos}
        base = cut_run.read_gates(R([]), "v1.3.5")
        for macos in ([job("macos 1/2", conclusion="failure"), job("macos 2/2")], [job("macos 1/2", status="queued", conclusion=None)]):
            g = cut_run.read_gates(R(macos), "v1.3.5")
            self.assertEqual(g["ubuntu"], base["ubuntu"])
            self.assertEqual(g["ubuntu"], "pass")
            self.assertIn(g["macos"], ("fail", "not run"))
        out = []
        with tempfile.TemporaryDirectory() as d:
            rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", d, "--apply", "--wait", "0"], Reader(JOBS3), out.append, lambda n: None, Clock())
        self.assertEqual(rc, 0)

    def test_a_macos_failure_leaves_the_cut_file_and_the_cut_run_exit_the_same(self):
        """DoD-4 (AP4): the cut file and the exit code of cut_run are the same whatever macOS did, and the filer (a separate step) neither reads nor changes the cut file."""
        import datetime
        txt = "DAILY CUT (cut possible) last release v1.3.4 (abc12345) | 3 merged PRs since v1.3.4; 2 user-visible: #7, #9 | would cut v1.3.5: branch release-v1.3.5 and tag v1.3.5-rc1 on deadbeef | dry run: nothing created."
        sha = "deadbeef" + "0" * 32
        now = datetime.datetime(2026, 12, 2, 0, 0, 7, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))

        class R:
            def __init__(self, jobs):
                self.jobs = jobs

            def read(self, op, target, payload):
                if op == "run.list":
                    return {"runs": [{"id": 777, "name": "Tests", "status": "completed", "conclusion": "success", "created_at": "2026-12-02T00:10:00Z", "head_sha": sha}]}
                return {"run": 777, "jobs": self.jobs}

        def cut(macos):
            with tempfile.TemporaryDirectory() as st:
                with open(os.path.join(st, "cut.apply"), "w") as fh:
                    fh.write("1\n")                                    # row 2195: an empty cut.apply is refused (no cut)
                os.makedirs(os.path.join(st, "cut-dry"))
                for slot in ("2026-11-30-12", "2026-12-01-00", "2026-12-01-12"):
                    with open(os.path.join(st, "cut-dry", slot + ".json"), "w") as fh:
                        json.dump({"slot": slot, "when": slot + ":00", "exit": 0, "state": "cut", "alert": "no", "clean": True}, fh)
                rc = cut_run.main(["--state", st], run=lambda argv: (0, txt + "\n"), reader=R([job("ubuntu 1/1")] + macos), alert=lambda why: {"status": "sent"},
                                  now=now, out=lambda x: None, sleep=lambda n: None, clock=lambda: 0.0, slot_alert=lambda why, slot, kind: {"status": "sent"})
                path = os.path.join(st, "cut.json")
                self.assertTrue(os.path.isfile(path))
                with open(path) as fh:
                    got = json.load(fh)
                return rc, got, path, st
        rc0, base, _, _ = cut([])
        self.assertEqual((rc0, base["ubuntu"]), (0, "pass"))
        for macos in ([job("macos 1/2", conclusion="failure"), job("macos 2/2")], [job("macos 1/2", status="queued", conclusion=None)]):
            rc, got, path, st = cut(macos)
            self.assertEqual(rc, rc0)
            self.assertIn(got["macos"], ("fail", "not run"))
            self.assertEqual({k: v for k, v in got.items() if k != "macos"}, {k: v for k, v in base.items() if k != "macos"})
        # the filer is a separate step: it does not change the cut file (bytes and mtime) and cut_run is not wired to it
        with tempfile.TemporaryDirectory() as st:
            out_dir = st                                       # the filer writes into the folder that holds the cut file
            cf = os.path.join(st, "cut.json")
            with open(cf, "w") as fh:
                json.dump(base, fh)
            os.utime(cf, (1, 1))
            with open(cf, "rb") as fh:
                before = fh.read()
            rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", out_dir, "--apply", "--wait", "0"], Reader(JOBS3), lambda x: None, lambda n: None, Clock())
            self.assertEqual(rc, 0)
            self.assertGreater(len(os.listdir(out_dir)), 1)
            with open(cf, "rb") as fh:
                self.assertEqual(fh.read(), before)
            self.assertEqual(os.stat(cf).st_mtime, 1)
        with open(os.path.join(ROOT, "tools", "cut_run.py")) as fh:
            self.assertNotIn("macos_shard_filer", fh.read())

    def test_the_draft_release_is_tech_debt_priority_and_the_ledger_release_none(self):
        ds = f.drafts_for(f.settle(f.shard_states(JOBS3), 5), "v1.3.5", "123", LOG)
        for d in ds:
            self.assertEqual((d["board_release"], d["ledger_release"]), ("Tech Debt - Priority", "none"))
            self.assertTrue(f.check_draft(d))
        with tempfile.TemporaryDirectory() as t:
            for bad in (dict(ds[0], board_release="v1.3"), dict(ds[1], ledger_release="v1.3")):
                with self.assertRaises(ValueError):
                    f.write_drafts([bad], t)
            self.assertEqual(os.listdir(t), [])

    def test_hostile_job_and_log_input_makes_no_draft_and_no_crash(self):
        jobs = [job("macos 1/2\nx", conclusion="failure"), job("macos 3/2", conclusion="failure"), job("macos 0/2", conclusion="failure"), "junk", None, {"name": 5}]
        self.assertEqual([(x["i"], x["n"], x["state"]) for x in f.shard_states(jobs)], [(0, 0, "not run")])   # unreadable macOS names: filed as not run
        self.assertEqual([(x["i"], x["n"], x["state"]) for x in f.shard_states([])], [(0, 0, "not run")])
        self.assertEqual(f.drafts_for([], "v1.3.5", "1"), [])
        sh = f.settle(f.shard_states([job("macos 1/2", conclusion="failure")]), 1)
        d = f.drafts_for(sh, "v1.3.5", "12ab", "x" * (10 * 1024 * 1024))[0]
        self.assertIsNone(d["run_id"])
        self.assertIn("Run id: NOT CHECKED", d["body"])
        self.assertIn("NOT CHECKED", d["body"])
        self.assertEqual(f.drafts_for(sh, "v1.3.5\nx", "1"), [])
        self.assertEqual(len(f.drafts_for(sh, "v1.3.5", "1", "FAIL: test_a (m.C)\n" * 3)[0]["body"].split("m.C.test_a")) - 1, 1)

    def test_a_macos_wait_timeout_is_recorded_as_not_run(self):
        c = Clock()
        reads = []

        def read():
            reads.append(1)
            return [job("macos 1/1", status="in_progress", conclusion=None)]
        shards, waited = f.wait_shards(read, 60, 300, c.sleep, c)
        self.assertEqual([s["state"] for s in shards], ["not run"])
        self.assertIn("timeout", shards[0]["note"])
        self.assertLessEqual(waited, 300)
        self.assertLessEqual(len(reads), 6)
        self.assertIn("after %d s" % waited, shards[0]["note"])
        self.assertEqual(f.WAIT, 5400)

    def test_the_filer_is_dry_by_default(self):
        out = []
        with tempfile.TemporaryDirectory() as d:
            out_dir = os.path.join(d, "o")
            rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", out_dir, "--wait", "0"], Reader(JOBS3), out.append, lambda n: None, Clock())
            self.assertEqual(rc, 0)
            self.assertFalse(os.path.exists(out_dir))
        self.assertTrue(any(l.startswith("DRY: 2 drafts") for l in out))
        self.assertTrue(any("Tech Debt: macOS shard 2/3" in l for l in out))
        with open(FILER) as fh:
            self.assertNotIn("crontab", fh.read())

    def test_no_mac_empty_none_raising_or_hung_read_is_filed_not_run(self):
        for jobs in ([], None, [job("ubuntu 1/1")]):
            out = []
            with tempfile.TemporaryDirectory() as d:
                rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", d, "--apply", "--wait", "0"], Reader(jobs), out.append, lambda n: None, Clock())
                self.assertEqual(rc, 0)
                files = [n for n in os.listdir(d) if n != "keys.json"]
                self.assertEqual(len(files), 1)
                with open(os.path.join(d, files[0])) as fh:
                    dr = json.load(fh)
            self.assertEqual((dr["state"], dr["board_release"], dr["ledger_release"]), ("not run", "Tech Debt - Priority", "none"))
        def boom():
            raise RuntimeError("x")
        shards, _ = f.wait_shards(boom, 1, 0, lambda n: None, Clock())
        self.assertEqual([s["state"] for s in shards], ["not run"])
        import threading
        ev = threading.Event()
        shards, _ = f.wait_shards(lambda: ev.wait(5), 1, 0, lambda n: None, Clock(), read_timeout=0.05)
        ev.set()
        self.assertEqual([s["state"] for s in shards], ["not run"])

    def test_github_style_names_and_missing_shards_are_filed(self):
        got = {(s["i"], s["n"]): s["state"] for s in f.shard_states([job("engine (macos-latest, 1/4)", conclusion="failure"), job("MacOS 5/4", conclusion="failure"), job("macos 2/4")])}
        self.assertEqual(got[(1, 4)], "fail")
        self.assertEqual(got[(2, 4)], "pass")
        self.assertEqual(got[(3, 4)], "not run")      # never inferred pass
        self.assertEqual(got[(4, 4)], "not run")
        self.assertEqual(got[(0, 0)], "not run")      # "MacOS 5/4" cannot be read: filed

    def test_run_id_must_be_ascii_digits(self):
        sh = f.settle(f.shard_states([job("macos 1/1", conclusion="failure")]), 1)
        d = f.drafts_for(sh, "v1.3.5", "2\u00b3")[0]
        self.assertIsNone(d["run_id"])

    def test_tags_that_differ_never_share_a_file_or_key_and_v_prefix_is_one(self):
        sh = f.settle(f.shard_states([job("macos 1/1", conclusion="failure")]), 1)
        a = f.drafts_for(sh, "v1.0.0-a_b", "1")[0]
        b = f.drafts_for(sh, "v1.0.0-a-b", "1")[0]
        self.assertNotEqual(f._fname(a["key"]), f._fname(b["key"]))
        self.assertEqual(f.drafts_for(sh, "1.0.0", "1")[0]["key"], f.drafts_for(sh, "v1.0.0", "1")[0]["key"])

    def test_a_failed_write_is_rc_2_the_filers_own_honest_failure(self):
        with tempfile.TemporaryDirectory() as d:
            fp = os.path.join(d, "afile")
            open(fp, "w").close()
            out = []
            rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", fp, "--apply", "--wait", "0"], Reader(JOBS3), out.append, lambda n: None, Clock())
            self.assertEqual(rc, 2)
            self.assertTrue(any("NOT DONE" in l for l in out))
            od = os.path.join(d, "o")
            os.makedirs(od)
            with open(os.path.join(od, "keys.json"), "w") as fh:
                fh.write("[" * 100000)
            rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", od, "--apply", "--wait", "0"], Reader(JOBS3), out.append, lambda n: None, Clock())
            self.assertEqual(rc, 2)

    def test_rc_0_when_filed_and_when_already_filed(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):
                out = []
                rc = f.main(["--tag", "v1.3.5", "--run-id", "1", "--out-dir", d, "--apply", "--wait", "0"], Reader(JOBS3), out.append, lambda n: None, Clock())
                self.assertEqual(rc, 0)
                self.assertTrue(any(l.startswith("FILED:") for l in out))

    def test_a_planted_symlink_at_the_old_tmp_name_is_not_followed(self):
        with tempfile.TemporaryDirectory() as d:
            victim = os.path.join(d, "victim.txt")
            with open(victim, "w") as fh:
                fh.write("keep")
            od = os.path.join(d, "o")
            os.makedirs(od)
            sh = f.settle(f.shard_states([job("macos 1/1", conclusion="failure")]), 1)
            dr = f.drafts_for(sh, "v1.3.5", "1")
            os.symlink(victim, os.path.join(od, f._fname(dr[0]["key"]) + ".tmp"))
            os.symlink(victim, os.path.join(od, "keys.json.tmp"))
            f.write_drafts(dr, od)
            with open(victim) as fh:
                self.assertEqual(fh.read(), "keep")
            self.assertTrue(os.path.exists(os.path.join(od, f._fname(dr[0]["key"]))))
            self.assertEqual(sorted(n for n in os.listdir(od) if n.startswith(".stage-")), [])

    def test_a_bad_tag_with_a_non_pass_shard_is_not_checked_rc_2_and_a_fifo_keys_file_does_not_hang(self):
        failed = [job("macos 1/1", conclusion="failure")]
        for tag in ("latest", "v1.3", "v1.3.5+b", "1.3.5\n"):
            out = []
            rc = f.main(["--tag", tag, "--run-id", "1", "--out-dir", tempfile.gettempdir(), "--wait", "0"], Reader(failed), out.append, lambda n: None, Clock())
            self.assertEqual(rc, 2, tag)
            self.assertTrue(any(l.startswith("NOT CHECKED:") for l in out), tag)
        out = []
        rc = f.main(["--tag", "latest", "--run-id", "1", "--out-dir", tempfile.gettempdir(), "--wait", "0"], Reader([job("macos 1/1")]), out.append, lambda n: None, Clock())
        self.assertEqual(rc, 0)       # an all-pass read needs no filing: no NOT CHECKED
        with tempfile.TemporaryDirectory() as d:
            os.mkfifo(os.path.join(d, "keys.json"))
            with self.assertRaises(Exception):
                f.write_drafts(f.drafts_for(f.settle(f.shard_states(failed), 1), "v1.3.5", "1"), d)   # raises at once, never blocks on the FIFO


if __name__ == "__main__":
    unittest.main()
