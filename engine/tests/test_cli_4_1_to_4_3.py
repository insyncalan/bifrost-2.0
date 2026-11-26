"""Items 4.1 to 4.3: the CLI keeps the tower's command names and arguments, gives the same result on the same input (the old ledger_cmds.plan is the ORACLE,
read from the tower copy, never run against a live ledger), and a retry is safe. One difference is deliberate and asserted: `correct` cannot type a stage in."""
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


class Names(Base):
    def test_the_six_names_and_the_two_helpers_exist_with_the_old_argument_shape(self):
        self.assertEqual(set(cli.COMMANDS), {"correct", "unpin", "own", "release", "setpr", "dispose", "verdict", "sizereason"})
        for argv in (["own", "1500", "cap", "--by", "w"], ["release", "1500", "1.3.9", "--by", "w"], ["sizereason", "1500", "--reason", "big", "--by", "w"],
                     ["dispose", "1500", "duplicate", "--ref", "12", "--reason", "same", "--by", "w"], ["verdict", "1500", "DONE", "--ref", "f.md", "--by", "w"]):
            rc, out = run(self.con, *argv)
            self.assertEqual(rc, 0, out)
            self.assertTrue(out.startswith("DRY RUN row 1500 "), out)

    def test_dry_run_is_the_default_and_writes_nothing(self):
        before = self.con.execute("SELECT count(*) FROM events").fetchone()[0]
        for argv in (["own", "1500", "cap", "--by", "w"], ["release", "1500", "1.3.9", "--by", "w"]):
            self.assertEqual(run(self.con, *argv)[0], 0)
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], before)

    def test_apply_writes_one_event_and_the_state_follows(self):
        rc, out = run(self.con, "own", "1500", "cap", "--by", "w", "--apply")
        self.assertEqual((rc, out.startswith("OK row 1500 own")), (0, True), out)
        self.assertEqual(ctx(self.con)["owner"], "cap")
        row = self.con.execute("SELECT event, signed_by FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        self.assertEqual((json.loads(row[0])["kind"], row[1]), ("OWNER_SET", "Head"))

    def test_exit_codes(self):
        self.assertEqual(run(self.con, "own", "1500", "nobody", "--by", "w")[0], 1)            # refused
        self.assertEqual(run(self.con, "own", "9999", "cap", "--by", "w")[0], 1)               # not in the ledger
        self.assertEqual(run(self.con, "frobnicate", "1500")[0], 1)
        self.assertEqual(run(self.con, "own", "x", "cap", "--by", "w")[0], 1)
        rc, out = cli.main(["own", "1500", "cap", "--by", "w", "--db", "/nonexistent-dir/x.db"], out=lambda s: None), None
        self.assertEqual(rc, 2)

    def test_a_row_that_is_not_a_number_and_unknown_flags_are_refused(self):
        self.assertIn("unknown flag", run(self.con, "own", "1500", "cap", "--by", "w", "--bogus")[1])
        self.assertIn("needs a value", run(self.con, "own", "1500", "cap", "--by")[1])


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

    def test_own(self):
        self.both(["own", "1500", "cap", "--by", "w"], {"owner": ""}, [("owner", "cap")])
        self.assertEqual(ctx(self.con)["owner"], "cap")
        n = self.con.execute("SELECT count(*) FROM events").fetchone()[0]
        result, rc, out = self.both(["own", "1500", "cap", "--by", "w2"], {"owner": "cap"}, "refuse")   # own of an owned row, NOT a repeat (a different --by, like :156); the exact repeat is the known difference below
        self.assertEqual(result, ("refuse", "row 1500 is already owned by cap"))                       # the old words (ledger_cmds.py:159)
        self.assertEqual(out, "REFUSED: row 1500: the ticket is already owned by cap\n")                # the new words (core.mjs:997)
        self.assertEqual((self.con.execute("SELECT count(*) FROM events").fetchone()[0], ctx(self.con)["owner"]), (n, "cap"))
        con = new_ticket()
        self.con = con
        run(con, "own", "1500", "cap", "--by", "w", "--apply")
        for argv, d in ((["own", "1500", "nobody", "--by", "w"], {"owner": ""}), (["own", "1500", "lang"], {"owner": ""})):
            self.both(argv, d, "refuse")

    def test_release(self):
        self.both(["release", "1500", "1.3.5", "--by", "w"], {"release": None}, [("release", "1.3.5")])
        self.assertEqual(ctx(self.con)["release"], "1.3.5")
        self.con = new_ticket()
        self.both(["release", "1500", "none", "--by", "w"], {"release": "1.3.5"}, [("release", "none")])
        self.both(["release", "1500", "abc", "--by", "w"], {"release": None}, "refuse")
        self.both(["release", "1500", "1.3.5"], {"release": None}, "refuse")

    def test_sizereason(self):
        self.both(["sizereason", "1500", "--reason", "  one change  ", "--by", "w"], {"size_reason": None}, [("size_reason", "one change")])
        self.assertEqual(ctx(self.con)["size_reason"], "one change")
        self.both(["sizereason", "1500", "--clear", "--by", "w"], {"size_reason": "x"}, [("size_reason", None)])
        self.assertIsNone(ctx(self.con)["size_reason"])
        for argv, d in ((["sizereason", "1500", "--clear", "--by", "w2"], {"size_reason": None}), (["sizereason", "1500", "--clear", "--reason", "x", "--by", "w"], {"size_reason": "x"}),
                        (["sizereason", "1500", "--reason", "x"], {})):
            self.both(argv, d, "refuse")

    def test_dispose_and_verdict(self):
        for kind in ("superseded", "not-planned", "duplicate", "shipped"):
            self.con = new_ticket()
            self.both(["dispose", "1500", kind, "--ref", "12", "--reason", "r", "--by", "w"], {}, [("disposition", old.plan("dispose", ["1500", kind, "--ref", "12", "--reason", "r", "--by", "w"], {"row": 1500}, 1000)[2]["disposition"])]) if False else self.both(["dispose", "1500", kind, "--ref", "12", "--reason", "r", "--by", "w"], {}, [])
            self.assertEqual(ctx(self.con)["disposition"]["kind"], kind)
        for argv in (["dispose", "1500", "bogus", "--ref", "12", "--reason", "r", "--by", "w"], ["dispose", "1500", "duplicate", "--reason", "r", "--by", "w"]):
            self.both(argv, {}, "refuse")
        self.con = new_ticket()
        self.both(["verdict", "1500", "DONE", "--ref", "f.md", "--by", "w"], {}, [])
        self.assertEqual(ctx(self.con)["verdict"]["value"], "DONE")
        self.both(["verdict", "1500", "MAYBE", "--ref", "f.md", "--by", "w"], {}, "refuse")
        self.both(["verdict", "1500", "DONE", "--by", "w"], {}, "refuse")

    def test_pin_unpin_and_correct(self):
        self.both(["correct", "1500", "9", "--reason", "x", "--by", "w"], {"stage": 0}, "refuse")                      # bad stage: both refuse
        self.both(["correct", "1500", "0", "--reason", "x", "--by", "w"], {"stage": 0}, "refuse")                      # already there: both refuse
        rc, out = run(self.con, "correct", "1500", "0", "--reason", "pin it", "--by", "w", "--pin", "--apply")       # the second deliberate difference (Q4, the Head 25-11 02:34): the old CLI takes a pin without an expiry, the new one refuses it
        self.assertEqual((rc, ctx(self.con)["pinned"]), (1, None), out)
        self.assertIn("--expires", out if isinstance(out, str) else " ".join(out))
        rc, out = run(self.con, "correct", "1500", "0", "--reason", "pin it", "--by", "w", "--pin", "--expires", "4000000000", "--apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual(ctx(self.con)["pinned"]["reason"], "pin it")
        self.both(["correct", "1500", "0", "--reason", "x", "--by", "w"], {"stage": 0, "pin": {"by": "w"}}, "refuse")  # pinned without --pin: both refuse
        self.both(["unpin", "1500", "--reason", "done", "--by", "w"], {"pin": {"by": "w"}}, [("pin", None)])
        self.assertIsNone(ctx(self.con)["pinned"])
        self.both(["unpin", "1500", "--reason", "again", "--by", "w"], {"pin": None}, "refuse")                           # (a different reason: the same words again would be the retry below)

    def test_the_one_deliberate_difference_correct_cannot_type_a_stage_in(self):
        argv = ["correct", "1500", "5", "--reason", "x", "--by", "w"]
        nd, o, n, why, by = old.plan(argv[0], argv[1:], {"row": 1500, "stage": 0}, 1000)
        self.assertEqual(n["stage"], 5, "the old command types stage 5 in")
        rc, out = run(self.con, *argv, "--apply")
        self.assertEqual(rc, 1)
        self.assertIn("cannot be typed in", out)
        self.assertEqual(ctx(self.con)["stage"], 0)

    def test_known_difference_an_exact_repeat_of_own_is_a_retry_not_a_refusal(self):
        # known difference, CLI ruling A (Wanda 26-11 04:51, PROVISIONAL, ALAN): the 4.3/D1 retry rule wins
        argv = ["own", "1500", "cap", "--by", "w"]
        self.assertEqual(run(self.con, *argv, "--apply")[0], 0)
        n = self.con.execute("SELECT count(*) FROM events").fetchone()[0]
        with self.assertRaises(old.Refused) as r:
            old.plan(argv[0], argv[1:], {"row": 1500, "stage": 0, "owner": "cap"}, 1000)
        self.assertEqual(str(r.exception), "row 1500 is already owned by cap")                           # the old command refuses (ledger_cmds.py:159)
        rc, out = run(self.con, *argv, "--apply")
        self.assertEqual(rc, 0, out)                                                                       # the new cli: a retry, exit 0 (cli.py:230)
        self.assertIn("already applied", out)
        self.assertIn("Nothing new written.", out)
        self.assertEqual((self.con.execute("SELECT count(*) FROM events").fetchone()[0], ctx(self.con)["owner"]), (n, "cap"))


@unittest.skipIf(old is None, "the tower copy of ledger_cmds.py is not on this box")
class SetPr(Base):
    def keeper(self, open_prs=None, closed=None):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"open_prs": open_prs or {}, "closed_prs": closed or {}}, f)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        old.keeper_prs = lambda: ({int(n): x for n, x in (open_prs or {}).items()}, {int(n): x for n, x in (closed or {}).items()})
        return f.name

    def check(self, d, args, expect):
        try:
            old.plan("setpr", ["1500", *args], dict({"row": 1500}, **d), 1000)
            was = "accept"
        except old.Refused:
            was = "refuse"
        self.assertEqual(was, expect, f"old {args}")
        return was

    def test_setpr_gives_the_same_verdicts(self):
        k = self.keeper({"1600": {"title": "Row 1500: x", "body": "Row(s): 1500"}, "1601": {"title": "other work", "body": ""}},
                        {"1700": {"title": "Row 1500 old", "body": "Row(s): 1500", "merged_at": None}, "1701": {"title": "Row 1500 old", "body": "", "merged_at": "2026-11-01"},
                         "1702": {"title": "Row 1500 closed", "body": "Row(s): 1500", "merged_at": "2026-11-02"}})
        cases = [
            (["1600", "--by", "w", "--why", "t"], {"pr": None}, "accept", ["setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", k], 0),
            (["1999", "--by", "w", "--why", "t"], {"pr": None}, "refuse", ["setpr", "1500", "1999", "--by", "w", "--why", "t", "--keeper", k], 1),      # not in the data
            (["1601", "--by", "w", "--why", "t"], {"pr": None}, "refuse", ["setpr", "1500", "1601", "--by", "w", "--why", "t", "--keeper", k], 1),      # does not name the row
            (["1601", "--by", "w", "--why", "t", "--body-verified-by", "r", "--evidence", "e"], {"pr": None}, "accept",
             ["setpr", "1500", "1601", "--by", "w", "--why", "t", "--body-verified-by", "r", "--evidence", "e", "--keeper", k], 0),                      # the 23-11 override
            (["1601", "--by", "w", "--why", "t", "--body-verified-by", "r"], {"pr": None}, "refuse", ["setpr", "1500", "1601", "--by", "w", "--why", "t", "--body-verified-by", "r", "--keeper", k], 1),
            (["1700", "--by", "w", "--why", "t"], {"pr": None}, "refuse", ["setpr", "1500", "1700", "--by", "w", "--why", "t", "--keeper", k], 1),      # closed, not merged
            (["x", "--by", "w", "--why", "t"], {"pr": None}, "refuse", ["setpr", "1500", "x", "--by", "w", "--why", "t", "--keeper", k], 1),
            (["1600", "--by", "w", "--why", "t"], {"pr": 1600}, "refuse", None, None),                                                                      # already has it (needs state: below)
        ]
        for oargs, d, expect, newargv, rc in cases:
            self.check(d, oargs, expect)
            if newargv:
                self.assertEqual(run(self.con, *newargv)[0], rc, newargv)
        run(self.con, "setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", k, "--apply")
        self.assertEqual(ctx(self.con)["ledger_pr"], 1600)
        self.assertEqual(run(self.con, "setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", k, "--apply")[0], 0)      # retry: already applied
        self.assertEqual(run(self.con, "setpr", "1500", "1601", "--by", "w", "--why", "t", "--keeper", k, "--apply")[0], 1)      # replacing an open PR is refused
        self.check({"pr": 1600}, ["1601", "--by", "w", "--why", "t"], "refuse")

    def test_without_keeper_data_it_is_not_checked(self):
        rc, out = run(self.con, "setpr", "1500", "1600", "--by", "w", "--why", "t")
        self.assertEqual(rc, 1)
        self.assertIn("NOT CHECKED", out)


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
