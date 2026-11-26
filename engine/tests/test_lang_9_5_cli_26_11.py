"""Plan box 9.5 (Lang, 26-11, head 14777f2): cli.py:151-152, setpr when the PR is not in the Keeper data.
The code refuses: "PR %d is not in the Keeper data (open_prs/closed_prs): NOT CHECKED". Before this file no test named that line
(its twin for the OLD PR at cli.py:171 is pinned by test_mutants_python_25_11 C15).
Pinned here as the head does it today: with and without --apply, the NOT CHECKED line is printed, rc 1, and no event is written
(the event count stays at the 1 CREATED event; the row keeps no PR).
Mutants killed (skeptic report Lang-tick-skeptic-6a3ee89-26-11.md, 9.5):
  M9b2: the missing PR is treated as a merged PR that names the row -> "OK row 1500 setpr: pr None -> 1600", rc 0, 2 events.
  M9b:  the missing PR is treated as a merged PR with an empty title -> refused for another reason ("does not name row").
Path: BIFROST_BUILD, else the folder above tests/ (this file is meant to sit in build/tests/).
The shared xhelpers engine XE is never closed here."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

BUILD = Path(os.environ.get("BIFROST_BUILD") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(BUILD))
sys.path.insert(0, str(BUILD / "tests"))
from bifrost import cli, db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE  # noqa: E402

LINE = "REFUSED: row 1500: PR 1600 is not in the Keeper data (open_prs/closed_prs): NOT CHECKED"

# Keeper data that does not hold PR 1600: empty, and with other PRs (open and closed, merged and naming the row) present.
KEEPERS = {
    "empty": {"open_prs": {}, "closed_prs": {}},
    "others": {
        "open_prs": {"1601": {"title": "Row 1500: other", "body": ""}},
        "closed_prs": {"1599": {"title": "Row 1500: older", "body": "", "merged_at": "2026-11-25T10:00:00Z"}},
    },
}


class SetprPrNotInKeeper(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.addCleanup(self.con.close)
        r = ledger.submit(self.con, {"ticket": "1500", "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"},
                                     "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
        self.assertEqual(r["status"], "accepted", r)

    def keeper(self, data):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(data, f)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def run_(self, *argv):
        lines = []
        try:
            rc = cli.main(list(argv), con=self.con, engine=XE, out=lines.append, now=1000)
        except Exception as e:  # noqa: BLE001
            self.fail(f"the command ended with an error, not an answer: {e!r}")
        return rc, "\n".join(lines)

    def events(self):
        return self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def test_cli_151_152_a_pr_not_in_the_keeper_data_is_not_checked_and_not_written(self):
        """cli.py:151-152: rc 1, the NOT CHECKED line exactly, events unchanged (1), the row keeps no PR; with and without --apply."""
        for name, data in KEEPERS.items():
            for apply in ((), ("--apply",)):
                with self.subTest(keeper=name, apply=apply):
                    self.setUp()  # a fresh ledger per case: a write in one case cannot change the next
                    rc, out = self.run_("setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", self.keeper(data), *apply)
                    self.assertEqual((rc, out), (1, LINE))
                    self.assertEqual(self.events(), 1)
                    self.assertIsNone(view(ledger.load_state(self.con, "1500"))["ledger_pr"])

    def test_the_same_pr_once_in_the_keeper_data_is_written(self):
        """Control: the refusal above is about the missing PR only; the same command with PR 1600 open and naming the row is OK, rc 0, 2 events."""
        k = self.keeper({"open_prs": {"1600": {"title": "Row 1500: fix", "body": ""}}, "closed_prs": {}})
        rc, out = self.run_("setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", k, "--apply")
        self.assertEqual((rc, out), (0, "OK row 1500 setpr: pr None -> 1600"))
        self.assertEqual(self.events(), 2)


if __name__ == "__main__":
    unittest.main()
