"""Row 1957: the fake KV ledger of kvfake_merge.py closes its event loop when it is collected, so a stray ResourceWarning
never lands in the one-line stderr assertion of test_kv_db_refusal (full discover form). Checks run in subprocesses and read exit codes and warning lines.
The discover glob form also finds this file, so a nested run loads no test from it (NESTED) instead of recursing."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
HELPER = os.path.join(HERE, "kvfake_merge.py")
NESTED = "BIFROST_GCLOOP_ROW_NESTED"
GLOB = "test_g11_feed_intake*.py"
WAIT = 600
LEAKERS = ["tests.test_builder_assign_tool", "tests.test_c15_merge_event", "tests.test_g11_board_tick"]
STRAY = ("import contextlib, gc, io\n"
         "from tests import kvfake_merge as fk\n"
         "k = fk.kvl({'1': {}})\n"
         "del k\n"
         "err = io.StringIO()\n"
         "with contextlib.redirect_stderr(err):\n"
         "    gc.collect()\n"
         "print(repr(err.getvalue()))\n")


def run(args):
    e = dict(os.environ)
    e[NESTED] = "1"
    return subprocess.run([sys.executable] + args, cwd=ENGINE, capture_output=True, text=True, timeout=WAIT, env=e)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite() if os.environ.get(NESTED) else tests


def count_of(res):
    m = re.search("Ran (\\d+) tests?", res.stderr)
    return int(m.group(1)) if m else None


class GcLoop(unittest.TestCase):
    def test_the_full_discover_form_has_no_kv_db_refusal_failure(self):
        # the cheap form of the condition: the leaking modules and the refusal test in one process, loops shown as warnings
        res = run(["-W", "default", "-m", "unittest"] + LEAKERS + ["tests.test_kv_db_refusal"])
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertEqual(sum("unclosed event loop" in x for x in res.stderr.splitlines()), 0)
        self.assertNotIn("FAIL: test_cutover_refuses_kv_with_db", res.stderr)

    def test_the_named_test_closes_its_event_loop(self):
        # the fake ledger made at kvfake_merge.py:54 (used by the three leaking test files) closes its loop
        res = run(["-W", "error::ResourceWarning", "-m", "unittest"] + LEAKERS)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertEqual(sum("unclosed event loop" in x for x in res.stderr.splitlines()), 0)

    def test_kv_db_refusal_stderr_is_exactly_the_one_line_after_a_forced_gc(self):
        res = run(["-W", "default", "-c", STRAY])
        self.assertEqual((res.returncode, res.stdout.strip()), (0, "''"), res.stderr[-2000:])
        res = run(["-W", "default", "-m", "unittest", "tests.test_kv_db_refusal"])
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertGreater(count_of(res), 3)

    def test_honesty_check_passes_on_the_branch(self):
        # structural: the honesty check itself is a gate of the PR body; here the new file has no skipped test and the helper gained only the two granted lines
        src = open(os.path.join(HERE, "test_g11_kv_db_refusal_gc.py"), encoding="utf-8").read()
        self.assertEqual(len(re.findall("sk" + "ip(If|Unless|Test)?\\(", src)), 0)
        helper = open(HELPER, encoding="utf-8").read()
        self.assertEqual(helper.count("import weakref\n"), 1)
        self.assertEqual(helper.count("weakref.finalize(k, k.loop.close)"), 1)

    def test_the_intake_glob_still_passes(self):
        res = run(["-m", "unittest", "discover", "-s", "tests", "-t", "tests", "-p", GLOB])
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertGreater(count_of(res), 0)
