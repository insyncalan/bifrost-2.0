"""Row ?: queue_tick accepts a relay login as the COMMENTER of the read_record, like live_gates (RELAY_LOGINS); a stranger commenter stays refused; a relay login as the READER stays refused (read_record.py:292); a missing commenter stays NOT CHECKED; queue_tick and live_gates give the same verdict."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import queue_tick as qt  # noqa: E402
from bifrost import live_gates, read_record  # noqa: E402

HEAD = "a" * 8 + "b" * 32
AT = 1700000000
NOW = AT + 1000


def rec(by="reader-b", commenter="reader-b", verdict="APPROVE"):
    r = {"sha8": HEAD[:8], "head": HEAD, "verdict": verdict, "by": by, "at": AT}
    if commenter is not None:
        r["commenter"] = commenter
    return r


def tick_verdict(r):
    got, why = qt.reads_of({"read_record": r})
    return ("pass" if got else "none") if why is None else why.split(":")[0]


def gate_verdict(r):
    row = {"pr": 7, "owner": "owner-a", "read_record": r}
    facts = {"pr": 7, "head_sha": HEAD, "pr_author": "builder-x", "reads": []}
    v, _ = live_gates._read(row, facts, HEAD, 4, NOW)
    return v


class QueueRelay(unittest.TestCase):
    def test_relay_commenter_is_accepted_any_case(self):
        for c in ("dume", "insyncalan", "Dume", "INSYNCALAN", " InSyncAlan "):
            got, why = qt.reads_of({"read_record": rec(commenter=c)})
            self.assertIsNone(why, c)
            self.assertEqual(got[0]["reader"], "reader-b")

    def test_stranger_commenter_is_refused(self):
        for c in ("someone-else", "dume-x"):
            got, why = qt.reads_of({"read_record": rec(commenter=c)})
            self.assertIsNone(got)
            self.assertTrue(why.startswith("REFUSED: "), c)

    def test_relay_login_as_reader_is_refused(self):
        for by in ("dume", "InSyncAlan", "dume[bot]"):
            for c in (by, "dume", "reader-b"):
                got, why = qt.reads_of({"read_record": rec(by=by, commenter=c)})
                self.assertIsNone(got, (by, c))
                self.assertTrue(why.startswith("REFUSED: ") or why.startswith("NOT CHECKED: "), (by, c))

    def test_missing_or_non_string_commenter_is_not_checked(self):
        for c in (None, "", 5, ["dume"]):
            r = rec(commenter="x")
            if c is None:
                r.pop("commenter")
            else:
                r["commenter"] = c
            got, why = qt.reads_of({"read_record": r})
            self.assertIsNone(got)
            self.assertTrue(why.startswith("NOT CHECKED: "), c)

    def test_parity_with_live_gates(self):
        # live_gates._read does not look at the record's commenter at all, so for a stranger commenter the tick is STRICTER (refuses; the gate passes): the tick never passes what the gate does not.
        same = [rec(commenter=c) for c in ("reader-b", "dume", "InSyncAlan")] + [rec(by="dume", commenter="dume"), rec(by="insyncalan", commenter="reader-b"), rec(by="DUME", commenter="dume")]
        for r in same:
            t, g = tick_verdict(r), gate_verdict(r)
            self.assertEqual(t == "pass", g == "pass", (r, t, g))
        stranger = rec(commenter="someone-else")
        self.assertEqual(tick_verdict(stranger), "REFUSED")
        self.assertEqual(live_gates.RELAY_LOGINS, read_record.RELAY_LOGINS)


if __name__ == "__main__":
    unittest.main()
