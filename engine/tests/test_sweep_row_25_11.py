"""25-11 12:35, the Head (M20919): Lang's az 6, a regression of f4a0a91: a stored row that is no object (null, [], a text, a number) stopped the sweep of every other row. It is listed and nothing is sent to it; the rows before and after it are swept as before. An engine that is down still raises."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def rows(*tickets):
    con, t = db.migrate(db.connect()), XT(2)
    for k in tickets:
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": k, "event": ev, "signed_by": by, "order_ref": f"{k}{n}", "ts": ts}, XE)["status"] == "accepted"
    return con, t.s["stage_since"]


class Sweep(unittest.TestCase):
    def test_the_other_rows_are_swept(self):
        for odd in ("null", "[]", '"x"', "5", "true", "[1]"):
            con, since = rows("A", "M", "Z")
            con.execute("UPDATE tickets SET snapshot = ? WHERE ticket = 'M'", (odd,))
            res = scheduler.run_once(con, since + 2 * H + 60, XE)
            self.assertEqual(res.get("frozen"), ["M"], odd)
            got = {r[0] for r in con.execute("SELECT DISTINCT ticket FROM events WHERE signed_by = 'Scheduler'")}
            self.assertEqual(got, {"A", "Z"}, odd)

    def test_an_engine_that_is_down_still_raises(self):
        class Down:
            def __getattr__(self, name):
                raise RuntimeError("the engine is down")
        con, since = rows("A")
        with self.assertRaises(RuntimeError):
            scheduler.run_once(con, since + 2 * H + 60, Down())

    def test_a_sound_file_lists_nothing(self):
        con, since = rows("A")
        self.assertNotIn("frozen", scheduler.run_once(con, since + 60, XE))


if __name__ == "__main__":
    unittest.main()
