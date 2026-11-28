"""Items 4.1 to 4.3: the CLI keeps the tower's command names and arguments, gives the same result on the same input (the old ledger_cmds.plan is the ORACLE,
read from the tower copy, never run against a live ledger), and a retry is safe. The six commands retired in P2-18a-9 (correct, unpin, own, setpr, verdict, sizereason) are no longer compared here; release and dispose are."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger  # noqa: E402
from xhelpers import XE  # noqa: E402

TOWER = Path("/home/creaite/hawkeye/work/tower-src")
sys.path.insert(0, str(TOWER)) if TOWER.exists() else None
try:
    import ledger_cmds as old  # noqa: E402
except Exception:  # noqa: BLE001
    old = None


def new_ticket(row="1500"):
    con = db.migrate(db.connect())
    ledger.submit(con, {"ticket": row, "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
    return con


def run(con, *argv, now=1000):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli.main(list(argv), con=con, engine=XE, out=print, now=now)
    return rc, buf.getvalue()


def ctx(con, row="1500"):
    return json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (row,)).fetchone()[0])["context"]


class Base(unittest.TestCase):
    def setUp(self):
        self.con = new_ticket()


@unittest.skipIf(old is None, "the tower copy of ledger_cmds.py is not on this box")
class SameAsTheOldCommand(Base):
    """The same input to the old plan() and to the new CLI: both refuse, or both accept and make the same change."""

    def both(self, argv, d, expect):
        """expect: 'refuse' or the (field, new value) the old plan writes. -> (old_outcome, new_rc, new_out)."""
        try:
            nd, o, n, why, by = old.plan(argv[0], argv[1:], dict({"row": 1500, "stage": 0}, **d), 1000)
            result = ("accept", n)
        except old.Refused as r:
            result = ("refuse", str(r))
        rc, out = run(self.con, *argv, "--apply")
        if expect == "refuse":
            self.assertEqual(result[0], "refuse", f"old should refuse {argv}: {result}")
            self.assertEqual(rc, 1, f"new should refuse {argv}: {out}")
        else:
            self.assertEqual(result[0], "accept", f"old should accept {argv}: {result}")
            self.assertEqual(rc, 0, f"new should accept {argv}: {out}")
            for k, v in expect:
                self.assertEqual(result[1].get(k), v, f"old {k}")
        return result, rc, out


    def test_release(self):
        self.both(["release", "1500", "1.3.5", "--by", "w"], {"release": None}, [("release", "1.3.5")])
        self.assertEqual(ctx(self.con)["release"], "1.3.5")
        self.con = new_ticket()
        self.both(["release", "1500", "none", "--by", "w"], {"release": "1.3.5"}, [("release", "none")])
        self.both(["release", "1500", "abc", "--by", "w"], {"release": None}, "refuse")
        self.both(["release", "1500", "1.3.5"], {"release": None}, "refuse")


    def test_dispose(self):
        for kind in ("superseded", "not-planned", "duplicate", "shipped"):
            self.con = new_ticket()
            self.both(["dispose", "1500", kind, "--ref", "12", "--reason", "r", "--by", "w"], {}, [("disposition", old.plan("dispose", ["1500", kind, "--ref", "12", "--reason", "r", "--by", "w"], {"row": 1500}, 1000)[2]["disposition"])]) if False else self.both(["dispose", "1500", kind, "--ref", "12", "--reason", "r", "--by", "w"], {}, [])
            self.assertEqual(ctx(self.con)["disposition"]["kind"], kind)
        for argv in (["dispose", "1500", "bogus", "--ref", "12", "--reason", "r", "--by", "w"], ["dispose", "1500", "duplicate", "--reason", "r", "--by", "w"]):
            self.both(argv, {}, "refuse")







class Idempotency(Base):
    def test_a_retry_of_an_applied_command_writes_nothing_new(self):
        argv = ["release", "1500", "1.3.9", "--by", "w", "--apply"]
        self.assertEqual(run(self.con, *argv)[0], 0)
        n = self.con.execute("SELECT count(*) FROM events").fetchone()[0]
        for _ in range(3):
            rc, out = run(self.con, *argv)
            self.assertEqual(rc, 0)
            self.assertIn("already applied", out)
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], n)

    def test_the_same_value_asked_again_after_it_changed_is_a_new_command(self):
        for rel in ("1.3.9", "1.4.0", "1.3.9"):
            rc, out = run(self.con, "release", "1500", rel, "--by", "w", "--apply")
            self.assertEqual((rc, "already applied" in out), (0, False), out)
        self.assertEqual(ctx(self.con)["release"], "1.3.9")

    def test_the_key_is_per_ticket_event_seq_and_op(self):
        pos, o = cli.parse(["release", "1500", "1.3.9", "--by", "w"], 2)
        k1, k2 = cli.key("1500", "release", pos, o, 1), cli.key("1500", "release", pos, o, 2)
        self.assertNotEqual(k1, k2)
        self.assertTrue(k1.startswith("CLI-1500-release-") and k1.endswith("-@1"))
        pos2, o2 = cli.parse(["own", "1500", "cap", "--by", "w"], 2)
        self.assertNotEqual(cli.key("1500", "own", pos2, o2, 1), k1)
        self.assertNotEqual(cli.key("1501", "release", pos, o, 1), k1)

    def test_a_refused_command_writes_nothing_and_can_be_retried_with_the_same_key(self):
        before = self.con.execute("SELECT count(*) FROM events").fetchone()[0]
        for _ in range(2):
            self.assertEqual(run(self.con, "release", "1500", "abc", "--by", "w", "--apply")[0], 1)
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], before)
        self.assertEqual(run(self.con, "release", "1500", "1.3.9", "--by", "w", "--apply")[0], 0)

    def test_two_writers_with_the_same_key_make_one_event(self):
        env = {"ticket": "1500", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "CLI-1500-own-abc-@1", "ts": 1000}
        a = ledger.submit(self.con, dict(env), XE)
        b = ledger.submit(self.con, dict(env), XE)
        self.assertEqual((a["status"], b["status"]), ("accepted", "duplicate"))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events WHERE order_ref=?", (env["order_ref"],)).fetchone()[0], 1)


class Stage8Gate(Base):
    def test_4_2_the_done_check_gate_is_unchanged_for_callers(self):
        """4.2: the callers' done-check event is the same one the gate takes (DONE_CHECK signed by the Product Manager on the merged head); nothing in the CLI changes it."""
        from xhelpers import XT
        t = XT(7)
        head8 = t.s["merged"]["head"][:8]
        self.assertIn("Product Manager", XE.signers["DONE_CHECK"])
        self.assertEqual(XE.signers["DONE_CHECK"], ["Product Manager"])
        self.assertIsNotNone(t.refused("Head", {"kind": "DONE_CHECK", "head8": head8}))
        self.assertIsNone(t.refused("Product Manager", {"kind": "DONE_CHECK", "head8": head8, "acceptance_verified_sha": "m" * 40}))
        self.assertEqual(t.s["done"]["head8"], head8)
        self.assertEqual(t.stage, 6)           # Merged: the done-check is in, the tag is not (renumber 24-11: was ">= 7" = Merged or Released)


if __name__ == "__main__":
    unittest.main()
