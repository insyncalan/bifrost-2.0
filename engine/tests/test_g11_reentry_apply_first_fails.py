"""Row 2061 (G11): reentry_tick --apply when the FIRST of two stopped tickets fails: the second is still written (the loop goes on, never stops).
Fakes only, reused from test_g11_reentry_apply."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_reentry_apply import F, bump_before_update, run, stopped_pair  # noqa: E402


class FirstFails(unittest.TestCase):
    def check(self, k, code, out, line):
        self.assertEqual(code, 2)
        self.assertEqual([a["ticket"] for a in out["applied"]], ["9"])
        self.assertEqual(out["not_checked"], [line])
        self.assertEqual(k.bucket.updates, ["9"])
        self.assertEqual(k.bucket.row("9")["stage"], 2)
        self.assertIsNone(k.bucket.row("9").get("stopped"))
        self.assertEqual(k.bucket.row("7")["stage"], 1)
        self.assertIsNotNone(k.bucket.row("7").get("stopped"))

    def test_first_ticket_lost_compare_and_set_second_is_still_written(self):
        k = stopped_pair()
        bump_before_update(k, "7")
        code, out = run(k, [], apply=True, facts={"7": F, "9": F})
        self.check(k, code, out, "NOT CHECKED: ticket 7 not written (WrongLast)")

    def test_first_ticket_changed_since_the_read_second_is_still_written(self):
        k = stopped_pair()
        real_get = k.get
        k.get = lambda t: None if t == "7" else real_get(t)      # the NotChecked branch
        code, out = run(k, [], apply=True, facts={"7": F, "9": F})
        self.check(k, code, out, "NOT CHECKED: ticket 7 changed since the read (revision), nothing written")

    def test_first_ticket_guard_refusal_second_is_still_written(self):
        k = stopped_pair()
        real = k.guard.write

        async def refuse_7(b, key, *a, **kw):
            if key == "7":
                raise k.guard.StageGateRefused("row 7 stays")
            return await real(b, key, *a, **kw)
        with mock.patch.object(k.guard, "write", refuse_7):
            code, out = run(k, [], apply=True, facts={"7": F, "9": F})
        self.check(k, code, out, "NOT CHECKED: ticket 7 not written (StageGateRefused)")


if __name__ == "__main__":
    unittest.main()
