"""Row 2159: tools/pickup_cron.sh refuses a blank or multi-line quote, clears the old inputs, fails on a builder rc other than 0 or 2, and splits PICKUP_INPUTS_EXTRA on purpose without globbing.
Every test runs the real script in a stub sandbox (temp state folder, stub builder and stub tick); never real state."""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
SCRIPT = os.path.join(ROOT, "tools", "pickup_cron.sh")
INPUT_NAMES = ("claims", "deps", "files", "bodies", "stamps", "adds", "on-main", "open-prs", "repos", "heads")

STUB_BUILDER = '''import json, os, sys
a = sys.argv[1:]
out = a[a.index("--out") + 1]
os.makedirs(out, exist_ok=True)
with open(os.path.join(os.path.dirname(out), "builder-args.json"), "w") as fh:
    json.dump(a, fh)
if os.environ.get("STUB_BUILDER_SLEEP"):
    import time
    time.sleep(float(os.environ["STUB_BUILDER_SLEEP"]))
rc = int(os.environ.get("STUB_BUILDER_RC", "0"))
if rc in (0, 2) and not os.environ.get("STUB_BUILDER_NOFILES"):
    for n in %r:
        with open(os.path.join(out, n + ".json"), "w") as fh:
            fh.write("{}")
sys.exit(rc)
''' % (INPUT_NAMES,)

STUB_TICK = '''import json, os, sys
a = sys.argv[1:]
sd = a[a.index("--state-dir") + 1]
if os.environ.get("STUB_TICK_SLEEP"):
    import time
    time.sleep(float(os.environ["STUB_TICK_SLEEP"]))
rec = {"argv": a, "quote": a[a.index("--quote") + 1], "claims": open(a[a.index("--claims") + 1]).read() if os.path.exists(a[a.index("--claims") + 1]) else None}
with open(os.path.join(sd, "tick-ran.json"), "w") as fh:
    json.dump(rec, fh)
print("stub tick ran")
'''


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.st = os.path.join(self.d, "state")
        self.ck = os.path.join(self.d, "ck")
        os.makedirs(self.st)
        os.makedirs(os.path.join(self.ck, "tools"))
        for name, src in (("pickup_inputs.py", STUB_BUILDER), ("pickup_tick_run.py", STUB_TICK)):
            with open(os.path.join(self.ck, "tools", name), "w") as fh:
                fh.write(src)

    def run_script(self, quote="pickup test words 06-12 17:00", **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("PICKUP_QUOTE", "PICKUP_INPUTS_EXTRA", "PICKUP_CLARK_CHECKOUT")}
        env.update(PICKUP_STATE=self.st, PICKUP_CHECKOUT=self.ck, PICKUP_PYTHON="python3")
        if quote is not None:
            env["PICKUP_QUOTE"] = quote
        env.update(extra)
        return subprocess.run(["bash", SCRIPT], capture_output=True, text=True, env=env, timeout=60)

    def tick_ran(self):
        return os.path.exists(os.path.join(self.st, "tick-ran.json"))


class Defect2159(Sandbox):
    def test_a_blank_or_multiline_quote_is_not_checked(self):
        for shape in ("   ", " \t ", "\n", "first line\nsecond line", "words\n\nmore"):
            with self.subTest(shape=shape):
                r = self.run_script(quote=shape)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("NOT CHECKED", r.stdout)
                self.assertFalse(self.tick_ran())
                self.assertFalse(os.path.exists(os.path.join(self.st, "builder-args.json")))
        # a blank quote file is refused the same way
        with open(os.path.join(self.st, "pickup-quote.txt"), "w") as fh:
            fh.write("   \n")
        r = self.run_script(quote=None)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)
        self.assertFalse(self.tick_ran())

    def test_a_good_quote_still_runs_the_tick(self):
        r = self.run_script(quote="  pickup test words 06-12 17:00  ")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.tick_ran())

    def test_a_failing_builder_clears_inputs_and_fails_the_script(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(inputs)
        for n in INPUT_NAMES:
            with open(os.path.join(inputs, n + ".json"), "w") as fh:
                fh.write('{"stale": true}')
        r = self.run_script(STUB_BUILDER_RC="1")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len([ln for ln in r.stdout.splitlines() if ln.startswith("NOT CHECKED")]), 1, r.stdout)
        self.assertFalse(self.tick_ran())
        self.assertEqual([f for f in os.listdir(inputs) if f.endswith(".json")], [])

    def test_builder_rc_2_stays_tolerated(self):
        r = self.run_script(STUB_BUILDER_RC="2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.tick_ran())
        self.assertIn("stub tick ran", r.stdout)

    def test_pickup_inputs_extra_is_quoted_or_pinned(self):
        import json
        os.makedirs(os.path.join(self.d, "glob"))
        for f in ("aa.txt", "bb.txt"):
            open(os.path.join(self.d, "glob", f), "w").close()
        pattern = os.path.join(self.d, "glob", "*.txt")
        r = self.run_script(PICKUP_INPUTS_EXTRA="--sources mod:factory %s" % pattern)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.st, "builder-args.json")) as fh:
            args = json.load(fh)
        tail = args[args.index("--sources"):]
        self.assertEqual(tail, ["--sources", "mod:factory", pattern])      # split on spaces on purpose, never globbed
        with open(SCRIPT) as fh:
            self.assertIn("split on purpose", fh.read())

    def test_a_multiline_inputs_extra_is_not_checked(self):
        r = self.run_script(PICKUP_INPUTS_EXTRA="--a 1\n--b 2")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)
        self.assertFalse(self.tick_ran())
        self.assertFalse(os.path.exists(os.path.join(self.st, "builder-args.json")))

    def test_inputs_extra_quotes_are_literal(self):
        import json
        r = self.run_script(PICKUP_INPUTS_EXTRA='--x "a b" y\\ z')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.st, "builder-args.json")) as fh:
            args = json.load(fh)
        self.assertEqual(args[args.index("--x"):], ["--x", '"a', 'b"', "y\\", "z"])   # no shell quoting: split on spaces only

    def test_a_quote_with_an_interior_cr_is_not_checked(self):
        r = self.run_script(quote="a\rb")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)
        self.assertFalse(self.tick_ran())
        r = self.run_script(quote="words 1\r\n")      # a CR at the end is trimmed, as before
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_stale_dotfiles_in_inputs_are_cleared(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(inputs)
        for n in (".x.json", "claims.JSON", "claims.json", "notes.txt"):
            open(os.path.join(inputs, n), "w").close()
        r = self.run_script(STUB_BUILDER_RC="1")
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(os.listdir(inputs), [])

    def test_builder_rc_3_is_propagated_with_one_not_checked_line(self):
        r = self.run_script(STUB_BUILDER_RC="3")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(len([ln for ln in r.stdout.splitlines() if ln.startswith("NOT CHECKED")]), 1, r.stdout)
        self.assertFalse(self.tick_ran())

    def test_the_tick_gets_the_full_argument_list(self):
        import json
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.st, "tick-ran.json")) as fh:
            argv = json.load(fh)["argv"]
        i = os.path.join(self.st, "pickup-inputs")
        for flag, name in (("--claims", "claims"), ("--deps", "deps"), ("--files", "files"), ("--bodies", "bodies"), ("--stamps", "stamps"), ("--adds", "adds"), ("--on-main", "on-main"), ("--open-prs", "open-prs"), ("--repos", "repos"), ("--heads", "heads"), ("--merged-prs", "merged-prs")):
            self.assertEqual(argv[argv.index(flag) + 1], os.path.join(i, name + ".json"), flag)
        self.assertEqual(argv[argv.index("--quote") + 1], "pickup test words 06-12 17:00")
        self.assertEqual(argv[argv.index("--queue") + 1], os.path.join(self.st, "pickup-queue.json"))
        self.assertEqual(argv[argv.index("--state-dir") + 1], self.st)
        self.assertEqual(argv[argv.index("--checkout") + 1], self.ck)

    def test_builder_rc_2_with_no_files_still_runs_the_tick(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(inputs)
        open(os.path.join(inputs, "claims.json"), "w").write('{"stale": true}')
        r = self.run_script(STUB_BUILDER_RC="2", STUB_BUILDER_NOFILES="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.tick_ran())
        self.assertFalse(os.path.exists(os.path.join(inputs, "claims.json")))   # the stale file is gone, the tick sees none

    def test_the_script_has_no_apply_command(self):
        # the --apply line is untouched: still no --apply command in the repo script
        with open(SCRIPT) as fh:
            self.assertNotIn("--apply", "".join(ln for ln in fh if not ln.startswith("#")))

    def test_a_stale_claims_symlink_is_removed_not_followed(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(inputs)
        target = os.path.join(self.d, "other.json")
        open(target, "w").write('{"other": true}')
        os.symlink(target, os.path.join(inputs, "claims.json"))
        r = self.run_script(STUB_BUILDER_RC="2", STUB_BUILDER_NOFILES="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(inputs, "claims.json")))
        self.assertEqual(open(target).read(), '{"other": true}')   # the target is not touched

    def test_a_symlinked_inputs_folder_is_replaced_by_a_real_one(self):
        real = os.path.join(self.d, "realdir")
        os.makedirs(real)
        open(os.path.join(real, "claims.json"), "w").write('{"stale": true}')
        os.symlink(real, os.path.join(self.st, "pickup-inputs"))
        r = self.run_script(STUB_BUILDER_RC="2", STUB_BUILDER_NOFILES="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.islink(os.path.join(self.st, "pickup-inputs")))
        self.assertFalse(os.path.exists(os.path.join(self.st, "pickup-inputs", "claims.json")))

    def test_a_fifo_named_claims_json_is_removed(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(inputs)
        os.mkfifo(os.path.join(inputs, "claims.json"))
        r = self.run_script(STUB_BUILDER_RC="2", STUB_BUILDER_NOFILES="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(inputs, "claims.json")))

    def test_a_failed_delete_is_not_checked_and_no_tick_runs(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(inputs)
        open(os.path.join(inputs, "claims.json"), "w").write("{}")
        shim = os.path.join(self.d, "shim")
        os.makedirs(shim)
        with open(os.path.join(shim, "find"), "w") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(shim, "find"), 0o755)
        r = self.run_script(STUB_BUILDER_RC="2", STUB_BUILDER_NOFILES="1", PATH=shim + os.pathsep + os.environ["PATH"])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)
        self.assertFalse(self.tick_ran())

    def test_a_hung_builder_times_out_and_no_tick_runs(self):
        r = self.run_script(STUB_BUILDER_SLEEP="30", PICKUP_TIMEOUT="1")
        self.assertEqual(r.returncode, 124, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)
        self.assertFalse(self.tick_ran())

    def test_a_stale_claims_folder_is_removed_not_read_as_fresh(self):
        inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(os.path.join(inputs, "claims.json"))
        r = self.run_script(STUB_BUILDER_RC="2", STUB_BUILDER_NOFILES="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(inputs, "claims.json")))

    def test_a_hung_tick_times_out_with_a_not_checked_line(self):
        r = self.run_script(STUB_TICK_SLEEP="30", PICKUP_TIMEOUT="1")
        self.assertEqual(r.returncode, 124, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)

if __name__ == "__main__":
    unittest.main()
