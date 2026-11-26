"""25-11 04:50, Lang's list 9: a tag and its check are not taken while parts are missing (the 2 h of the first log, nos. 1 and 2 touch ruling 11: ALAN, built and taken out, M19748).
And Lang 04:48 (X4 b): an event that could not be read when it was accepted (the freeze) is listed on the row by a rebuild, because the events after it count now.
LIMIT: only the event that could not be read is listed, not what the events after it changed."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

H = 3600
ZERO = {"kind": "BUILD_LOG", "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


def at(t, e, s, by, ev):
    t.ts = e + s - 60
    return t.refused(by, ev)


class Partial(unittest.TestCase):
    def test_a_tag_and_its_check_wait_for_the_last_part(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        self.assertIn("part", t.refused("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}))
        self.assertIsNotNone(t.refused("Head", {"kind": "TAG_CHECK", "passed": True}))
        t = XT(7)
        self.assertIsNone(t.refused("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}))

    def test_an_old_log_that_has_one_folds(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        st = XE.decide(t._st, "CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}, t.ts + 60, fold=True)
        self.assertEqual(st["context"]["tag"]["name"], "v1.3.9")


class Unread(unittest.TestCase):
    def test_a_rebuild_lists_it_once_and_keeps_listing_it(self):
        t = XT(6)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        for n, (by, ev) in enumerate((("Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}), ("Head", {"kind": "OWNER_SET", "owner": "banner"}))):
            con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,?,?,ts+60,rulesets,to_state,to_state FROM events ORDER BY seq DESC LIMIT 1", (db.canon(ev), by, f"x{n}"))
        seq = len(t.log) + 1
        for _ in range(2):
            ledger.rebuild(con, XE)
            got = readapi.ticket(con, "T")["rule_changed"]
            self.assertEqual([(x["what"], x["seq"]) for x in got], [("event", seq)])
            self.assertTrue(got[0]["text"].startswith("rule changed since: event"), got)
        self.assertEqual(json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]["owner"], "banner")

    def test_the_door_never_marks_a_row(self):
        t = XT(6)
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}))
        self.assertNotIn("unread", t.s["flags"])


if __name__ == "__main__":
    unittest.main()
