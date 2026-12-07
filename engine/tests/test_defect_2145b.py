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

    def test_sqlite_one_passes_the_head_reader_to_entry_check(self):
        seen = []

        def spy(f, *a, **k):
            seen.append(k.get("head_reader"))
            raise RuntimeError("stop")
        with mock.patch.object(entry_check, "entry_check", spy), mock.patch.object(pickup_path, "stage_of", return_value=1), \
                mock.patch.object(pickup_path, "gather", return_value={}), mock.patch.object(pickup_path, "_sub"):
            with self.assertRaises(RuntimeError):
                pickup_path.one(None, "1", HEAD, PICKUP, {}, 0, False, None, head_reader=reader)
        self.assertEqual(seen, [reader])

    def test_dume_head_reader_reads_the_repo_of_the_ticket(self):
        calls = []

        def client(op, repo, branch, payload, requester, key, wait=0):
            calls.append((op, repo, branch))
            return {"status": "done", "detail": {"sha": "d" * 40}}
        r = pickup_path._dume_head_reader({"7": "bifrost-2.0"}, client=client)
        self.assertEqual(r("7"), "d" * 40)
        self.assertEqual(r("8"), "d" * 40)
        self.assertEqual([c[1] for c in calls], ["bifrost-2.0", "code"])
        self.assertEqual(calls[0][0], "commit.get")

    def test_dume_head_reader_none_on_a_non_done_answer(self):
        r = pickup_path._dume_head_reader(None, client=lambda *a, **k: {"status": "failed"})
        self.assertIsNone(r("7"))

    def test_sqlite_main_passes_a_reader(self):
        with mock.patch.object(pickup_path, "run", return_value={"rows": []}) as run_, mock.patch.object(pickup_path, "_dume_head_reader", return_value=reader):
            pickup_path.main(["1", "--db", "x.db", "--head", "a" * 40, "--quote", "go"])
        self.assertIs(run_.call_args.kwargs.get("head_reader"), reader)

    def test_kv_main_passes_a_reader(self):
        kvl = mock.Mock()
        with mock.patch.object(pickup_path.ctl_mod, "pause_view", return_value=("run", [])), mock.patch.object(pickup_path.kv_ledger, "open_live", return_value=kvl), mock.patch.object(pickup_path, "run_kv", return_value={"rows": []}) as run_, mock.patch.object(pickup_path, "_dume_head_reader", return_value=reader), mock.patch.object(pickup_path, "kv_exit", return_value=0):
            pickup_path.main(["1", "--kv", "--head", "a" * 40, "--quote", "go"])
        self.assertIs(run_.call_args.kwargs.get("head_reader"), reader)


if __name__ == "__main__":
    unittest.main()
