"""Box 4.4, ruling (2) of Wanda 26-11 07:37 (WO-M22713, design owner): "the pinned refusal names the owner, plus "by" if given; "owner not recorded" for imports
(core.mjs PR_SET, cli.py:97 and :139). Wording only." The exact words, in the machine (PR_SET) and in the CLI (correct, setpr), for a signed pin with and without `by`
and for an imported pin (owner null) with and without `by`. The refusal itself is not new (tests/test_lang_4_4_owner_26_11.py control). Scratch databases only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

WHEN = 2_000_000_000
NOW = 1_700_100_000


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


def signed(role, by=None):
    t = XT(3)
    ev = {"kind": "PIN", "reason": "freeze", "expires": WHEN}
    if by is not None:
        ev["by"] = by
    t.do(role, ev)
    con = db.migrate(db.connect())
    load(con, "1500", t)
    return t, con


def imported(pin):
    con = db.migrate(db.connect())
    importer.import_rows(con, [{"row": 1500, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "open issue", "pin": pin}], "f.json", 1_700_000_000, XE)
    return con


def cli_words(con, argv):
    out = []
    code = cli.main(argv, con=con, engine=XE, out=out.append, now=NOW)
    return code, "\n".join(out)


SETPR = ["setpr", "1500", "7", "--reason", "r", "--by", "x"]
CORRECT = ["correct", "1500", "3", "--reason", "r", "--by", "x"]


class TheWords(unittest.TestCase):
    def test_a_signed_pin_names_its_owner_and_by_if_given(self):
        for role, by, who in (("Head", None, "owner Head"), ("Human", "w", "owner Human, by w"), ("Head", "w", "owner Head, by w")):
            with self.subTest(role=role, by=by):
                t, con = signed(role, by)
                self.assertEqual(t.refused("Head", {"kind": "PR_SET", "pr": 7}), "the ticket is pinned (%s): unpin it first" % who)
                self.assertEqual(cli_words(con, SETPR), (1, "REFUSED: row 1500: row 1500 is pinned (%s): unpin it first" % who))
                self.assertEqual(cli_words(con, CORRECT), (1, "REFUSED: row 1500: row 1500 is pinned (%s): give --pin to re-pin, or unpin it first" % who))

    def test_an_imported_pin_says_owner_not_recorded(self):
        for pin, who in (({"stage": 2, "by": "w", "ts": 5, "reason": "kept"}, "owner not recorded, by w"), ({"stage": 2, "ts": 5, "reason": "kept"}, "owner not recorded"),
                         ({"stage": 2, "by": "  ", "ts": 5, "reason": "kept"}, "owner not recorded")):          # a blank `by` is not given
            with self.subTest(pin=pin):
                con = imported(pin)
                r = ledger.submit(con, {"ticket": "1500", "event": {"kind": "PR_SET", "pr": 7}, "signed_by": "Head", "order_ref": "p", "ts": NOW}, XE)
                self.assertEqual(r["status"], "rejected", r)
                self.assertIn("the ticket is pinned (%s): unpin it first" % who, r["reason"])
                self.assertEqual(cli_words(con, SETPR), (1, "REFUSED: row 1500: row 1500 is pinned (%s): unpin it first" % who))
                self.assertEqual(cli_words(con, ["correct", "1500", "2", "--reason", "r", "--by", "x"]),
                                 (1, "REFUSED: row 1500: row 1500 is pinned (%s): give --pin to re-pin, or unpin it first" % who))

    def test_the_old_words_are_gone(self):
        for f in ("xstate/core.mjs", "bifrost/cli.py"):
            text = (Path(__file__).resolve().parent.parent / f).read_text()
            self.assertNotIn("is pinned (by ", text, f)


if __name__ == "__main__":
    unittest.main()
