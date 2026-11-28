"""P8 first slice, 27-11: the release cut decisions in engine/release/cut_plan.py, one test per box of the P8 done list.
LIMIT: plain-data snapshots and scratch git repos only; no real Mergify run, no real GitHub release and no real publish is exercised;
box 5 runs check_release_assets.py against a stub `gh` and a stub `clark` package (the real one is not in this repo)."""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
import cut_plan  # noqa: E402

NOON, MIDNIGHT = "2026-11-27T12:00:00+04:00", "2026-11-28T00:00:00+04:00"


def merge(n, files=("src/clark/app.py",)):
    return {"row": "r%d" % n, "pr": n, "merge_sha": "m%d" % n, "files": list(files)}


def both_ready(main):
    """Two leads READY with evidence on every sha of main (the gate is tested in tests.test_p8_two_lead_ready)."""
    return [{"lead": l, "sha": c["sha"], "evidence": "ran the suite on the sha", "ready": True} for c in main for l in ("lead-a", "lead-b")]


def snap(n_visible, mac="ok", main=None):
    merges = [merge(i) for i in range(n_visible)] + [merge(90, ("docs/a.md",)), merge(91, ("src/clark/tests/test_a.py",))]
    main = main or [{"sha": "s1", "mergify": "success"}]
    return {"last_release": {"tag": "v1.0.0", "sha": "old"}, "next_tag": "v1.0.1", "merges": merges,
            "main": main,
            "mac": {"runner": "on", "build": mac}, "ready": both_ready(main), "epics": []}


class Cut(unittest.TestCase):
    def test_box1_four_user_visible_merges_no_cut_five_cut_at_both_times(self):
        for now in (NOON, MIDNIGHT):
            four = cut_plan.make_plan(snap(4), now, False, lambda a, b: True)
            self.assertFalse(four["cut"])
            self.assertIn("4 user-visible", four["reason"])
            self.assertIn("at or before s1", four["reason"])          # counted at the chosen sha, which is picked first
            five = cut_plan.make_plan(snap(5), now, False, lambda a, b: True)
            self.assertTrue(five["cut"])
        self.assertTrue(cut_plan.make_plan(snap(1), NOON, True, lambda a, b: True)["cut"])   # cut now: fewer is enough

    def test_box2_newest_mergify_green_sha_never_one_without_a_mergify_run(self):
        main = [{"sha": "new", "mergify": None}, {"sha": "red", "mergify": "failure"}, {"sha": "nokey"}, {"sha": "wait", "mergify": "pending"},
                {"sha": "odd", "mergify": "passed"}, {"sha": "good", "mergify": "success"}, {"sha": "older", "mergify": "success"}]
        self.assertEqual(cut_plan.make_plan(snap(5, main=main), NOON, False, lambda a, b: True)["sha"], "good")
        none = cut_plan.make_plan(snap(5, main=[{"sha": "new", "mergify": None}, {"sha": "nokey"}, {"sha": "wait", "mergify": "pending"}]), NOON, True, lambda a, b: True)
        self.assertFalse(none["cut"])                                  # not even "cut now" cuts without a green sha
        self.assertIn("no Mergify-green sha", none["reason"])
        self.assertIn("not checked is not a pass", none["reason"])

    def test_box3_row_merged_after_the_tagged_sha_stays_5_and_is_listed(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            shas = []
            for name in ("one", "two", "three"):
                Path(d, name).write_text(name)
                git("add", name)
                git("commit", "-q", "-m", name)
                shas.append(git("rev-parse", "HEAD"))
            s = snap(6, main=[{"sha": shas[1], "mergify": "success"}])
            for m in s["merges"]:
                m["merge_sha"] = shas[0]
            s["merges"][1]["merge_sha"] = shas[2]            # merged after the tagged sha
            plan = cut_plan.make_plan(s, NOON, False, cut_plan.git_is_ancestor(d), main_ref="HEAD")   # the scratch repo has no origin/main
        self.assertTrue(plan["cut"], plan["reason"])
        self.assertEqual((plan["sha"], plan["user_visible"]), (shas[1], 5))      # r1 merged after the sha: 6 visible, 5 count
        self.assertIn("r0", plan["released"])
        self.assertEqual(plan["stays_5"], ["r1"])
        self.assertNotIn("r1", plan["released"])

    def test_box4_mac_runner_off_release_still_published_with_tech_debt_ticket(self):
        s = snap(5)
        s["mac"] = {"runner": "off", "build": "not_run"}
        plan = cut_plan.make_plan(s, NOON, False, lambda a, b: True)
        self.assertTrue(plan["cut"])
        self.assertEqual(plan["steps"]["publish"], "after the asset check exits 0")
        t = plan["mac_ticket"]
        self.assertEqual((t["release"], t["ledger_release"]), ("Tech Debt - Priority", "none"))
        self.assertIn("Mac zip", t["title"])
        self.assertIsNone(cut_plan.make_plan(snap(5), NOON, False, lambda a, b: True)["mac_ticket"])

    def test_box5_check_release_assets_exit_0_on_the_drafted_release_publish_allowed_only_then(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "bin").mkdir()
            (d / "stub" / "clark").mkdir(parents=True)
            (d / "stub" / "clark" / "__init__.py").write_text("")
            (d / "stub" / "clark" / "updates.py").write_text(
                "SIGNATURE_SUFFIX = '.sig'\nclass UpdateError(Exception):\n    key = 'x'\n"
                "def signature_required(key=None, version=None):\n    return False\n")
            rel = ('[{"tag_name": "v1.3.0", "name": "clark 1.3.0", "draft": false, "prerelease": false, "body": "%s",'
                   ' "published_at": "2026-11-27T09:00:00Z", "assets": [{"name": "clark-1.3.0-mac.zip", "size": 5,'
                   ' "created_at": "2026-11-27T08:00:00Z"}]}]' % ("a1" * 32))
            (d / "release.json").write_text(rel.replace('"draft": false', '"draft": true').replace('"published_at": "2026-11-27T09:00:00Z"', '"published_at": null'))
            gh = d / "bin" / "gh"
            gh.write_text('#!/bin/sh\ncat "%s"\n' % (d / "release.json"))
            gh.chmod(gh.stat().st_mode | stat.S_IXUSR)
            env = {"PATH": str(d / "bin") + os.pathsep + os.environ["PATH"], "PYTHONPATH": str(d / "stub")}
            code, out = cut_plan.check_assets("v1.3.0", "owner/repo", env)
            self.assertEqual(code, 0, out)
            plan = cut_plan.with_asset_check(cut_plan.make_plan(snap(5), NOON, False, lambda a, b: True), code)
            self.assertEqual(plan["steps"]["publish"], "allowed")
            (d / "release.json").write_text(rel.replace('"draft": false', '"draft": true').replace("clark-1.3.0-mac.zip", "wrong.zip"))
            bad, _ = cut_plan.check_assets("v1.3.0", "owner/repo", env)
            self.assertEqual(bad, 1)
            self.assertTrue(cut_plan.with_asset_check(plan, bad)["steps"]["publish"].startswith("blocked"))

    def test_a_green_sha_that_is_not_on_main_is_not_picked(self):
        main = [{"sha": "fork", "mergify": "success"}, {"sha": "good", "mergify": "success"}]
        off_main = lambda a, b: a != "fork"                  # "fork" is on no line of main
        plan = cut_plan.make_plan(snap(5, main=main), NOON, False, off_main)
        self.assertEqual(plan["sha"], "good")
        self.assertIn("fork is not on main", plan["reason"])
        only = cut_plan.make_plan(snap(5, main=main[:1]), NOON, True, off_main)
        self.assertFalse(only["cut"])
        self.assertIn("fork is not on main", only["reason"])

    def test_merges_after_the_chosen_sha_do_not_count_toward_the_5(self):
        after = lambda a, b: a != "m0"                       # m0 merged after the chosen sha s1
        plan = cut_plan.make_plan(snap(5), NOON, False, after)
        self.assertFalse(plan["cut"])
        self.assertEqual(plan["user_visible"], 4)
        self.assertIn("4 user-visible", plan["reason"])
        self.assertEqual(cut_plan.make_plan(snap(5), NOON, True, after)["stays_5"], ["r0"])

    def test_a_git_error_is_not_checked_never_read_as_not_on_main(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(cut_plan.GitError):                       # not a repository: git exits 128, that is not "not an ancestor"
                cut_plan.git_is_ancestor(d)("a" * 40, "origin/main")
            subprocess.run(["git", "-C", d, "init", "-q"], check=True)
            with self.assertRaises(cut_plan.GitError):                        # an unknown sha: git exits 128 too
                cut_plan.git_is_ancestor(d)("a" * 40, "b" * 40)
        def broken(a, b):
            raise cut_plan.GitError("git exit 128")
        plan = cut_plan.make_plan(snap(5), NOON, True, broken)
        self.assertFalse(plan["cut"])
        self.assertIn("NOT CHECKED", plan["reason"])
        self.assertNotIn("not on main", plan["reason"])

    def test_a_row_on_hold_or_already_released_is_not_set_released(self):
        s = snap(8)                                           # r0 on hold and r1, r2 already released do not count toward the 5: r3..r7 are 5
        s["merges"][0]["work"] = "hold"
        s["merges"][1]["stage"] = "7"                         # already Released (old numbering) or 6
        s["merges"][2]["stage"] = "6"
        plan = cut_plan.make_plan(s, NOON, False, lambda a, b: True)
        self.assertTrue(plan["cut"], plan["reason"])
        self.assertEqual(sorted(plan["released"]), ["r3", "r4", "r5", "r6", "r7", "r90", "r91"])
        self.assertEqual(plan["stays_5"], ["r0"])             # on hold: stays Merged, listed
        self.assertEqual(plan["already_released"], ["r1", "r2"])
        self.assertIn("r0", plan["held"])


if __name__ == "__main__":
    unittest.main()
