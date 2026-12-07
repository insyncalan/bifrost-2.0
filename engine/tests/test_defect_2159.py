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
rc = int(os.environ.get("STUB_BUILDER_RC", "0"))
if rc in (0, 2):
    for n in %r:
        with open(os.path.join(out, n + ".json"), "w") as fh:
            fh.write("{}")
sys.exit(rc)
''' % (INPUT_NAMES,)

STUB_TICK = '''import json, os, sys
a = sys.argv[1:]
sd = a[a.index("--state-dir") + 1]
rec = {"quote": a[a.index("--quote") + 1], "claims": open(a[a.index("--claims") + 1]).read() if os.path.exists(a[a.index("--claims") + 1]) else None}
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

    def test_the_fix_touches_only_pickup_cron_sh(self):
        r = subprocess.run(["git", "diff", "--name-only", "origin/main...HEAD"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        changed = {ln for ln in r.stdout.splitlines() if ln}
        self.assertEqual(changed - {"tools/pickup_cron.sh", "engine/tests/test_defect_2159.py"}, set())
        self.assertIn("tools/pickup_cron.sh", changed)
        # the --apply line is untouched: still no --apply command in the repo script
        with open(SCRIPT) as fh:
            self.assertNotIn("--apply", "".join(ln for ln in fh if not ln.startswith("#")))


if __name__ == "__main__":
    unittest.main()
