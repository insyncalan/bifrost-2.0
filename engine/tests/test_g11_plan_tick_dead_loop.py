"""Row 2046 (G11): plan_tick.run() must finish on a chain of dead dependencies.
Pin: the dead-dependency loop marks a ticket dead (dead.add) so the next pass skips it. Without that line the
`while True` loop never ends and grows the not-checked list until the box is out of memory, with no assertion failing.
So the run happens in a child process with a hard timeout and a memory cap: a regression is a clean test failure, not a hang.
No live KV, no tower: the ledger and guard are the fakes of test_g11_plan_tick.py."""
import json
import os
import resource
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TIMEOUT = 10
MEM_CAP = 1 << 30      # 1 GiB of address space in the child

CHILD = r"""
import json, sys
sys.path[:0] = [%(tests)r, %(tools)r, %(engine)r]
import test_g11_plan_tick as base
rows = {"10": base.row(1), "20": base.row(1), "30": base.row(0), "40": base.row(1), "50": base.row(1)}
plan = {
    "10": base.hint(["99"]),        # 99 has no row: 10 is dead
    "20": base.hint(["10"]),        # waits on a dead ticket: dead
    "30": base.hint(["20"]),        # waits on that one: dead
    "40": base.hint(),              # free
    "50": base.hint(["40"]),        # waits on a live ticket: planned
}
plan_file, state = sys.argv[1], sys.argv[2]
json.dump(plan, open(plan_file, "w"))
k, g, b = base.ledger(rows)
out = []
code = base.tool().main(["--state-dir", state, "--plan", plan_file], ledger=k, now=base.NOW, out=out.append)
print(json.dumps({"code": code, "out": out, "writes": len(g.calls)}))
"""


def cap_memory():
    resource.setrlimit(resource.RLIMIT_AS, (MEM_CAP, MEM_CAP))


class DeadLoop(unittest.TestCase):
    def test_dead_dependency_chain_ends_with_not_checked_lines(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "state")
            os.mkdir(state)
            src = CHILD % {"tests": HERE, "tools": os.path.join(ROOT, "tools"), "engine": os.path.join(ROOT, "engine")}
            p = subprocess.Popen([sys.executable, "-B", "-I", "-c", src, os.path.join(d, "plan.json"), state],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=cap_memory, text=True,
                                 env={"PATH": os.environ.get("PATH", ""), "HOME": d})
            try:
                so, se = p.communicate(timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                self.fail("plan_tick.run did not finish in %d s: the dead-dependency loop spins (dead.add missing?)" % TIMEOUT)
            self.assertEqual(p.returncode, 0, se[-2000:])
            got = json.loads(so.strip().splitlines()[-1])
        self.assertEqual(got["code"], 2, got)
        nc = [x for x in got["out"] if x.startswith("NOT CHECKED:")]
        self.assertEqual(len(nc), 3, got["out"])      # one line per dead ticket, no repeats
        for t in ("10", "20", "30"):
            self.assertEqual(sum(1 for x in nc if x.startswith("NOT CHECKED: ticket %s: " % t)), 1, nc)
        self.assertIn("NOT CHECKED: ticket 10: depends on ticket 99, which has no row or is not planned", nc)
        self.assertIn("NOT CHECKED: ticket 20: depends on ticket 10, which has no row or is not planned", nc)
        self.assertIn("NOT CHECKED: ticket 30: depends on ticket 20, which has no row or is not planned", nc)
        self.assertTrue(got["out"][-1].endswith("rows=5 planned=2 written=0 not_checked=3"), got["out"][-1])
        self.assertEqual(got["writes"], 0)


if __name__ == "__main__":
    unittest.main()
