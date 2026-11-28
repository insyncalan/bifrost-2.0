"""W1-0: the one door to the state engine (decide.mjs). One functional test per behaviour, plus the bad inputs."""
import os
import unittest
from unittest import mock

from bifrost import decide as d

STREAM = [{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED"}, {"type": "NOPE"}, {"type": "HOLD_SET", "actor": "x", "reason": "r"}]


class Decide(unittest.TestCase):
    def test_new_ticket_lands_in_backlog(self):
        a = d.decide(None, {"type": "TICKET_CREATED"})
        self.assertTrue(a["ok"])
        self.assertEqual(a["state"], {"state": "0", "work": "active", "done_check_failed": False})

    def test_unlisted_event_is_refused_and_state_kept(self):
        st = d.decide(None, {"type": "TICKET_CREATED"})["state"]
        a = d.decide(st, {"type": "MERGED"})
        self.assertFalse(a["ok"])
        self.assertEqual(a["state"], st)

    def test_batch_equals_one_by_one(self):
        results, final = d.decide_batch(None, STREAM)
        st = None
        for e, r in zip(STREAM, results):
            one = d.decide(st, e)
            self.assertEqual(one["ok"], r["ok"])
            st = one["state"]
        self.assertEqual(st, final)
        self.assertEqual([r["ok"] for r in results], [True, True, False, True])

    def test_same_stream_twice_gives_the_same_answer(self):
        self.assertEqual(d.decide_batch(None, STREAM), d.decide_batch(None, STREAM))

    def test_bad_input_is_an_error_not_a_state(self):
        a = d.decide(None, {"no": "type"})
        self.assertFalse(a["ok"])

    def test_node_missing_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            with self.assertRaises(d.EngineError):
                d.decide(None, {"type": "TICKET_CREATED"})

    def test_no_secret_reaches_node(self):
        with mock.patch.dict(os.environ, {"SECRET_TOKEN": "x"}), mock.patch("subprocess.run") as run:
            run.return_value.stdout, run.return_value.returncode = '{"ok":true}', 0
            d.decide(None, {"type": "TICKET_CREATED"})
        self.assertNotIn("SECRET_TOKEN", run.call_args.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
