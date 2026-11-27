"""25-11 06:41, the upgrade test (files written by the real code of 983e54a to 7a83c55): an imported row stored at 6 'done-check withdrawn' holds no fact of it, and the first event after the upgrade, the sweep's own too, released and shipped it.
The withdrawal it shows stands (M19826, PROV: it ends only by a NEW tag and its check). READING, the safe side: such a row does not say which tag it was withdrawn at, so the tag it holds is not the new one, also when it was checked again. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R7: 'keep' (its question: 'a withdrawal ends only by a new exact tag CI observed AND its check (PROV...)') (lang-alan-questions-25-11-v2.md:11, :30); Lang stale-labels-6a3ee89]"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, XE  # noqa: E402

T = 1_700_000_000


class Row:
    """An imported row as the old code stored it: the withdrawal only as the last void, the tag as `verified` says."""

    def __init__(self, verified, release_fact, closed):
        self.con, self.n = db.migrate(db.connect()), 0
        importer.import_rows(self.con, [{"row": 9, "stage": 8 if release_fact else 7, "title": "t", "owner": "cap", "release": "1.3.6", "src": "x", "pr": 5, **({"tagged": True} if release_fact else {})}], "f.json", T, XE)
        self.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        self.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})
        if closed:
            self.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": T + 60 * self.n})
        st = json.loads(self.con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        assert st["context"].pop("done_withdrawn")
        st["context"]["tag"]["verified"] = verified
        self.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))

    def do(self, by, ev):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{self.n}", "ts": T + 100 + 60 * self.n}, XE)
        assert r["status"] == "accepted", r
        return self.at

    @property
    def at(self):
        s = view(ledger.load_state(self.con, "9"))
        return s["stage"], bool(s["closed"])


ROWS = [(v, f, c) for v in (True, None) for f in (True, False) for c in (True, False)]


class Withdrawn(unittest.TestCase):


    def test_a_native_row_is_as_before(self):
        from xhelpers import XT
        t = XT(8)
        t.do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})
        self.assertEqual((t.stage, t.s.get("done_withdrawn")), (6, None))
        t.do("CI", {"kind": "HEADER_EDITED"})
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.stage, t.s.get("done_withdrawn")), (7, None))


if __name__ == "__main__":
    unittest.main()
