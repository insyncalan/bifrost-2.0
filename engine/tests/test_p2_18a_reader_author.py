"""P2-18a-10b (tests first): a read result from the ticket's owner is refused. The owner is the one on the passed BUILD_ENTRY_CHECKED line (build.py entry_envelopes);
the reader is the `actor` of the read's QA_CHECK_RESULT line.
Source: PM 16:07 28-11 via WO-M30061: the owner is not a reader (refused), a read line with no actor is NOT CHECKED, a read by another reader counts. Plan row P2-18a-10b of plan PR #363
(docs/implementation-plan.md l.125, not yet on main): closes T2 entry_refusals READER_IS_AUTHOR (docs/p2-18-old-to-new-mapping.md l.219, GAP; old test engine/xstate/machine.mjs:15); Design L149: the read is by a fresh reader that never saw the build. Run: cd engine && python3 -m unittest tests.test_p2_18a_reader_author"""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from bifrost import qa  # noqa: E402

A = "a" * 40
T0 = 1795000000
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": True, "by_eye": False}


def line(check, **more):
    return dict({"kind": "QA_CHECK_RESULT", "check": check, "head": A, "result": "pass", "run_id": 1, "finished_at": "2026-11-27T02:00:00+04:00"}, **more)


def events(**read):
    return [{"kind": "BUILD_ENTRY_CHECKED", "result": "pass", "failing": [], "owner": "builder-a"}] + [line(c) for c in ("test_honesty", "scope", "ci")] + [line("read", **read)]


class TestReaderIsNotAuthor(unittest.TestCase):
    def verdict(self, evs):
        got = qa.results(evs)
        return got, qa.verdict("1712", NEED, got, A, ts=T0)

    def test_reader_equals_owner_is_refused(self):
        got, v = self.verdict(events(actor="builder-a"))
        self.assertIsNone(v, "the owner's own read passed the QA verdict: " + str(v and v["event"]["kind"]))
        self.assertNotEqual(got[A]["read"]["result"], "pass")

    def test_another_reader_is_accepted(self):
        got, v = self.verdict(events(actor="Hawk"))
        self.assertEqual((got[A]["read"]["result"], v and v["event"]["kind"]), ("pass", "QA_PASSED"))

    def test_a_read_line_without_an_actor_is_refused_as_not_checked(self):
        got, v = self.verdict(events())
        self.assertIsNone(v, "a read with no actor passed the QA verdict")
        self.assertEqual(got[A]["read"]["result"], "not checked")


if __name__ == "__main__":
    unittest.main()
