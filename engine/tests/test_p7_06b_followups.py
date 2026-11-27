"""P7-06b follow-up: tests for the two mutations the hostile reader found surviving.
(1) The (ticket, fixed_head) dedup in Collector._rework_fix (self.fixes) is EQUIVALENT to the dedup in Collector._put: the event id is
"rework-fix:<ticket stripped>:<head>", built from the very same pair the self.fixes key holds, and _put drops a repeated id (self.seen). Removing the self.fixes check therefore
changes no output; no test can tell the two apart, so this file pins the behaviour at the _rework_fix layer (one row however often, and however spelled, the same fix arrives).
(2) read_head is required: a record without a whole read_head is not emitted and takes no dedupe key (ruling 27-11), so a later whole record of the same fix is kept; github_lines.envelope also refuses it.
Offline. Run: cd engine && python3 -m unittest tests.test_p7_06b_followups"""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from bifrost import collector, github_lines

H2 = "c" * 40
PROOFS = {"honesty": H2, "named_tests": H2, "affected_tests": H2}


def payload(**kw):
    p = {"ticket": "9", "pr": 7, "fixed_head": H2, "fix_files": ["a.py"], "proofs": dict(PROOFS), "read_head": H2, "recorded_at": "2026-11-27T09:00:00Z"}
    p.update(kw)
    return p


def collector_with_out():
    out = []
    return collector.Collector(out.append), out


class DedupAtReworkFixLayer(unittest.TestCase):
    def test_1_same_fix_twice_is_one_row(self):
        c, out = collector_with_out()
        c._rework_fix(payload())
        c._rework_fix(payload())
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0]["name"], out[0]["ticket"], out[0]["fixed_head"]), ("REWORK_FIX_RECORDED", "9", H2))

    def test_2_same_fix_in_another_spelling_of_the_ticket_is_still_one_row(self):
        c, out = collector_with_out()
        for t in ("9", 9, " 9 "):
            c._rework_fix(payload(ticket=t))
        self.assertEqual(len(out), 1)

    def test_3_another_head_or_ticket_is_another_row(self):
        c, out = collector_with_out()
        c._rework_fix(payload())
        c._rework_fix(payload(fixed_head="d" * 40))
        c._rework_fix(payload(ticket="10"))
        self.assertEqual(len(out), 3)


class ReadHeadRequired(unittest.TestCase):
    def test_4_record_without_read_head_emits_nothing_and_the_envelope_refuses_it_anyway(self):
        c, out = collector_with_out()
        p = payload()
        del p["read_head"]
        c._rework_fix(p)
        self.assertEqual(out, [])                     # ruling 27-11: a record that is not whole is not emitted and takes no key
        line = dict(self._whole(), read_head=None)
        self.assertIsNone(github_lines.envelope(line))      # the envelope still refuses it (second wall)
        self.assertIsNotNone(github_lines.envelope(self._whole()))      # same record with read_head: accepted

    def test_5_read_head_that_is_not_a_sha_is_refused_too(self):
        for bad in (None, "", "abc", 123, "z" * 40):
            c, out = collector_with_out()
            c._rework_fix(payload(read_head=bad))
            self.assertEqual(out, [], bad)

    def test_6_a_record_that_is_not_whole_does_not_take_the_key_so_a_later_whole_one_is_kept(self):
        """ruling 27-11 20:50: the key is taken only when the record is whole; the same fix re-sent later WITH read_head reaches the ledger as ONE row."""
        c, out = collector_with_out()
        c._rework_fix(payload(read_head=None))
        self.assertEqual(out, [])
        c._rework_fix(payload())
        c._rework_fix(payload())
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["name"], "REWORK_FIX_RECORDED")
        self.assertIsNotNone(github_lines.envelope(out[0]))

    @staticmethod
    def _whole():
        c, out = collector_with_out()
        c._rework_fix(payload())
        return out[0]


if __name__ == "__main__":
    unittest.main()
