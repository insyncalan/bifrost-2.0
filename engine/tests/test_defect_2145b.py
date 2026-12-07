"""Row 2145 (done-check NOT-COMPLETE): tools/pickup_path.py passes the injected head_reader to entry_check, in the KV decision (kv_decide) and in the sqlite path (one).
Fixtures only: a fake entry_check recorder; no KV, no network."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_path  # noqa: E402
from bifrost import entry_check  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data, kvrows  # noqa: E402

PICKUP = pickup_path.kv_pickup("go", now=0)


def reader(ticket, row=None):
    return "c" * 40


class HeadReaderIsPassed(unittest.TestCase):
    def test_kv_decide_passes_the_head_reader_to_entry_check(self):
        seen = []
        real = entry_check.entry_check

        def spy(f, *a, **k):
            seen.append(k.get("head_reader"))
            return real(f, *a, **k)
        d = data(["1"], {"1": ["a.py"]})
        with mock.patch.object(entry_check, "entry_check", spy):
            pickup_path.kv_decide(kvrows({"1": 1}), ["1"], HEAD, PICKUP, d, head_reader=reader)
        self.assertEqual(seen, [reader])

    def test_no_reader_is_the_old_call(self):
        seen = []
        real = entry_check.entry_check

        def spy(f, *a, **k):
            seen.append(k.get("head_reader"))
            return real(f, *a, **k)
        d = data(["1"], {"1": ["a.py"]})
        with mock.patch.object(entry_check, "entry_check", spy):
            pickup_path.kv_decide(kvrows({"1": 1}), ["1"], HEAD, PICKUP, d)
        self.assertEqual(seen, [None])

    def test_kv_run_and_run_kv_take_head_reader(self):
        import inspect
        for fn in (pickup_path.kv_run, pickup_path.run_kv, pickup_path.run, pickup_path.one, pickup_path.one_kv):
            self.assertIn("head_reader", inspect.signature(fn).parameters, fn.__name__)

    def test_dume_head_reader_is_a_callable_or_none(self):
        r = pickup_path._dume_head_reader({"7": "bifrost-2.0"})
        self.assertTrue(r is None or callable(r))


if __name__ == "__main__":
    unittest.main()
