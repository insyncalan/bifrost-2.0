"""Row 2249: tools/pr_merged_cron.sh runs the shipped linker (tools/pr_link_merged.py --prs LIST) and then ONE mover step
(tools/merged_to_5.py --kv --prs LIST), both dry unless the apply flag is a regular, non-empty, non-symlink file, both only
when the age check of the list is rc 0. Stub tools in a tmp dir; the real tools are never run here."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")
FEEDER = os.path.join(ROOT, "tools", "pr_merged_feed.py")


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name
        self.st = os.path.join(self.d, "st")
        self.pd = os.path.join(self.st, "pr-merged")
        os.makedirs(self.pd)
        self.list = os.path.join(self.pd, "merged.json")
        self.flagl = os.path.join(self.pd, "apply-link")
        self.flagm = os.path.join(self.pd, "apply-move")
        self.log = os.path.join(self.pd, "cron.log")
        self.calls = os.path.join(self.d, "calls.txt")
        self.stubs = os.path.join(self.d, "stubs")
        os.makedirs(self.stubs)
        self.link = self.stub("link_stub.py", "link")
        self.mover = self.stub("mover_stub.py", "move")
        # row 2253: a gh_state stub that records nothing, so the linker/mover call lists below stay as they were
        self.gstate = os.path.join(self.stubs, "gstate_stub.py")
        with open(self.gstate, "w") as fh:
            fh.write("import sys\nsys.exit(0)\n")
        self.feed = os.path.join(self.stubs, "feed_stub.py")
        with open(self.feed, "w") as fh:
            fh.write("import sys\nsys.exit(2)\n")        # a feeder that writes nothing; the list on disk is kept
        self.fresh_list()

    def stub(self, name, tag, rc=0):
        p = os.path.join(self.stubs, name)
        with open(p, "w") as fh:
            fh.write("import sys\nopen(%r, 'a').write('%s ' + ' '.join(sys.argv[1:]) + '\\n')\nsys.exit(int(%r))\n" % (self.calls, tag, rc))
        return p

    def fresh_list(self, age=60):
        now = int(time.time())
        with open(self.list, "w") as fh:
            json.dump({"written_at": now - age, "window_from": now - 3 * 86400, "prs": []}, fh)

    def run_wrapper(self, **over):
        env = dict(os.environ, PR_MERGED_STATE=self.st, PR_MERGED_PYTHON=sys.executable, PR_MERGED_TOOL=self.link,
                   PR_MERGED_MOVER=self.mover, PR_MERGED_GSTATE=self.gstate, PR_MERGED_FEEDER=self.feed, PR_MERGED_FRESH=FEEDER)
        env.update(over)
        r = subprocess.run(["bash", WRAPPER], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def got(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as fh:
            return fh.read().splitlines()

    def go_live(self, link=True, move=True):
        for on, f in ((link, self.flagl), (move, self.flagm)):
            if on:
                with open(f, "w") as fh:
                    fh.write("live\n")

    def log_lines(self):
        with open(self.log) as fh:
            return fh.read().splitlines()


class AP1(Base):
    def test_the_wrapper_runs_the_shipped_linker(self):
        with open(WRAPPER) as fh:
            src = fh.read()
        self.assertIn("tools/pr_link_merged.py", src)
        self.assertNotIn("pr_merged_link", src)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "tools", "pr_link_merged.py")))
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.got()[0], "link --prs %s" % self.list)
        self.assertNotIn("link=absent", self.log_lines()[0])

    def test_an_absent_linker_or_mover_is_a_visible_not_checked(self):
        rc, o, e = self.run_wrapper(PR_MERGED_TOOL=os.path.join(self.d, "nope.py"))
        self.assertEqual(rc, 2)
        self.assertEqual(sum(1 for l in o.splitlines() if "NOT CHECKED" in l), 1, o)
        self.assertIn("link=absent", self.log_lines()[-1])
        self.assertEqual(self.got(), ["move --kv --prs %s --flag-stuck %s" % (self.list, os.path.join(os.path.dirname(self.list), "stuck-seen.json") + " --read-old 5")])        # the mover still ran, dry
        os.unlink(self.calls)
        rc, o, e = self.run_wrapper(PR_MERGED_MOVER=os.path.join(self.d, "nope.py"))
        self.assertEqual(rc, 2)
        self.assertEqual(sum(1 for l in o.splitlines() if "NOT CHECKED" in l), 1, o)
        self.assertIn("mover=absent", self.log_lines()[-1])
        self.assertEqual(self.got(), ["link --prs %s" % self.list])


class AP2(Base):
    def test_the_wrapper_runs_the_mover_after_the_linker(self):
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.got(), ["link --prs %s" % self.list, "move --kv --prs %s --flag-stuck %s" % (self.list, os.path.join(os.path.dirname(self.list), "stuck-seen.json") + " --read-old 5")])
        self.assertIn("link=0", self.log_lines()[0])
        self.assertIn("mover=0", self.log_lines()[0])

    def test_the_default_tools_are_the_shipped_names_under_the_checkout(self):
        ck = os.path.join(self.d, "ck")
        os.makedirs(os.path.join(ck, "tools"))
        for n, tag in (("pr_link_merged.py", "link"), ("merged_to_5.py", "move")):
            with open(self.stub("x_" + n, tag)) as src, open(os.path.join(ck, "tools", n), "w") as fh:
                fh.write(src.read())
        env = dict(PR_MERGED_CHECKOUT=ck)
        rc, o, e = self.run_wrapper(PR_MERGED_TOOL="", PR_MERGED_MOVER="", **env)         # empty = the defaults apply (${VAR:-default})
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.got(), ["link --prs %s" % self.list, "move --kv --prs %s --flag-stuck %s" % (self.list, os.path.join(os.path.dirname(self.list), "stuck-seen.json") + " --read-old 5")])

    def test_the_shipped_tools_accept_the_arguments_the_wrapper_passes(self):
        """the original bug class: the wrapper passed --merged to a linker that takes --prs. --help only: nothing is read or written."""
        for tool, flags in (("pr_link_merged.py", ("--prs", "--apply")), ("merged_to_5.py", ("--kv", "--prs", "--apply"))):
            r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", tool), "--help"], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            for f in flags:
                self.assertIn(f, r.stdout, (tool, f))
            self.assertNotIn("--merged", r.stdout, tool)
        with open(WRAPPER) as fh:
            src = fh.read()
        self.assertIn('--prs "$LIST"', src)
        self.assertNotIn("--merged", src)


class AP3(Base):
    def test_a_stale_list_runs_neither_tool(self):
        self.fresh_list(age=3 * 3600)
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertEqual(self.got(), [])
        self.assertEqual(sum(1 for l in o.splitlines() if "NOT CHECKED" in l), 1, o)
        self.assertEqual(len(self.log_lines()), 1)

    def test_a_stale_list_with_both_switches_live_runs_nothing_and_logs_mover_skipped(self):
        self.go_live()
        self.fresh_list(age=3 * 3600)
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertEqual(self.got(), [])
        self.assertIn("link=skipped", self.log_lines()[-1])
        self.assertIn("mover=skipped", self.log_lines()[-1])

    def test_a_missing_list_runs_neither_tool(self):
        os.unlink(self.list)
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertEqual(self.got(), [])
        self.assertEqual(sum(1 for l in o.splitlines() if "NOT CHECKED" in l), 1, o)


class AP4(Base):
    def test_dry_and_apply_arguments_reach_both_tools(self):
        L, M = "link --prs %s" % self.list, "move --kv --prs %s --flag-stuck %s" % (self.list, os.path.join(os.path.dirname(self.list), "stuck-seen.json") + " --read-old 5")
        rc, o, e = self.run_wrapper()                                   # both flags absent: both dry
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.got(), [L, M])
        self.assertIn("mode=dry mover_mode=dry", self.log_lines()[-1])
        os.unlink(self.calls)
        for flag in (self.flagl, self.flagm):                           # a folder, a symlink to a non-empty file, an empty file: never live, either switch
            for bad in ("dir", "link", "empty"):
                if bad == "dir":
                    os.mkdir(flag)
                elif bad == "link":
                    os.rmdir(flag)
                    os.symlink(self.list, flag)
                else:
                    os.unlink(flag)
                    open(flag, "w").close()
                self.run_wrapper()
            os.unlink(flag)
        self.assertTrue(all("--apply" not in c for c in self.got()), self.got())
        self.assertEqual(len(self.got()), 12)
        os.unlink(self.calls)
        self.go_live(link=True, move=False)                             # the linker switch alone: only the linker gets --apply
        self.run_wrapper()
        self.assertEqual(self.got(), [L + " --apply", M])
        self.assertIn("mode=apply mover_mode=dry", self.log_lines()[-1])
        os.unlink(self.calls)
        os.unlink(self.flagl)
        self.go_live(link=False, move=True)                             # the mover switch alone: only the mover gets --apply
        self.run_wrapper()
        self.assertEqual(self.got(), [L, M + " --apply"])
        self.assertIn("mode=dry mover_mode=apply", self.log_lines()[-1])
        os.unlink(self.calls)
        self.go_live()                                                  # both switches
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.got(), [L + " --apply", M + " --apply"])
        self.assertIn("mode=apply mover_mode=apply", self.log_lines()[-1])

    def test_the_old_single_apply_file_switches_nothing(self):
        with open(os.path.join(self.pd, "apply"), "w") as fh:
            fh.write("live\n")
        self.run_wrapper()
        self.assertTrue(all("--apply" not in c for c in self.got()), self.got())
        self.assertEqual(len(self.got()), 2)

    def test_rc_is_2_if_either_tool_fails(self):
        table = {(0, 0): 0, (1, 0): 2, (0, 1): 2, (2, 2): 2}
        for (lr, mr), want in table.items():
            link = self.stub("l%d.py" % lr, "link", lr)
            mover = self.stub("m%d.py" % mr, "move", mr)
            rc, o, e = self.run_wrapper(PR_MERGED_TOOL=link, PR_MERGED_MOVER=mover)
            self.assertEqual(rc, want, (lr, mr, o, e))

    def test_the_mover_still_runs_when_the_linker_fails(self):
        link = self.stub("lf.py", "link", 2)
        self.run_wrapper(PR_MERGED_TOOL=link)
        self.assertEqual([c.split()[0] for c in self.got()], ["link", "move"])


class AP5(Base):
    def test_the_wrapper_writes_only_its_own_files(self):
        fake = os.path.join(self.d, "bin")
        os.makedirs(fake)
        mark = os.path.join(self.d, "crontab-called")
        with open(os.path.join(fake, "crontab"), "w") as fh:
            fh.write("#!/bin/sh\necho x >> %s\n" % mark)
        os.chmod(os.path.join(fake, "crontab"), 0o755)
        self.go_live()
        before = set()
        for dp, dn, fn in os.walk(self.d):
            before |= {os.path.join(dp, f) for f in fn}
        rc, o, e = self.run_wrapper(PATH=fake + os.pathsep + os.environ["PATH"])
        self.assertEqual(rc, 0, o + e)
        self.assertFalse(os.path.exists(mark))
        after = set()
        for dp, dn, fn in os.walk(self.d):
            after |= {os.path.join(dp, f) for f in fn}
        new = after - before
        self.assertEqual({os.path.relpath(p, self.d) for p in new if not p.startswith(os.path.join(self.d, "stubs"))} - {"calls.txt"},
                         {os.path.relpath(self.log, self.d)})
        self.assertTrue(all(p.startswith(self.pd) or p == self.calls for p in new), new)
        with open(WRAPPER) as fh:
            self.assertNotIn("crontab ", fh.read().replace("Never edits the crontab", ""))


if __name__ == "__main__":
    unittest.main()
