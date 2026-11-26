"""25-11: numbers at the Python doors, each red first on the tree before. A number in text is plain digits 0 to 9 that name a whole number both languages keep (envelope.digits): "²" is a digit to
str.isdigit and an error to int, "1_0" and "٣" are numbers to int and to nobody else, 5000 digits are an error to int. PR 0 is no PR. The clocks and the size band of a gate file are numbers that make
sense, and the machine's door (generate.mjs) refuses what validate() refuses. The rejected list of an import names every row by its text.
LIMIT: a row id that is no number is named by its text as it stands; the scheduler reads the gate files at each sweep and asks validate() of none of them."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, envelope, importer, ledger, rulesets, scheduler  # noqa: E402
from bifrost.common import CONFIG  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

TOP = 2 ** 53 - 1
NO_NUMBERS = ("²", "٣", "1_0", "+5", "-5", " 5", "5\n", "5.0", "1e3", "", "x", "9" * 5000, str(TOP + 1))
ALL = rulesets.load_all()


def fresh():
    return db.migrate(db.connect())


class Numbers(unittest.TestCase):
    def test_a_number_in_text(self):
        for t in NO_NUMBERS:
            self.assertIsNone(envelope.digits(t), t[:20])
        for t, n in (("0", 0), ("5", 5), ("007", 7), ("1600", 1600), (str(TOP), TOP)):
            self.assertEqual(envelope.digits(t), n)


class Importer(unittest.TestCase):
    def run_(self, *rows, engine=None):
        con = fresh()
        try:
            return con, importer.import_rows(con, list(rows), "copy.json", 1000, engine or XE)
        except Exception as e:  # noqa: BLE001
            self.fail(f"one bad row stopped the whole import: {str(e)[:120]!r}")

    def test_pr_0_as_text_is_no_pr(self):
        for zero in ("0", "00", " 0 ", 0):
            with self.subTest(pr=zero):
                self.assertIsNone(importer.merged_pr({"pr": zero}))
                self.assertIsNone(importer.merged_pr({"prs": [zero]}))
                self.assertEqual(importer.merged_pr({"pr": zero, "prs": [11, "12"]}), 12)
                self.assertEqual(importer.merged_pr({"prs": [11, zero]}), 11)
        for pr, n in (("12", 12), (" 12 ", 12), ("012", 12), (12, 12), (True, None), (-3, None), ("-3", None), (2.0, None), (None, None), ("²", None), ("٣", None)):
            self.assertEqual(importer.merged_pr({"pr": pr}), n, pr)

    def test_a_merged_row_with_pr_0_as_text_gets_no_merge_fact_and_drops(self):
        for st in (7, 8):
            con, out = self.run_({"row": 1500, "stage": st, "release": "1.3.5", "pr": "0"})
            self.assertEqual((out["evidence"], [t for t, _ in out["no_full_evidence"]]), ({}, ["1500"]))
            s = view(ledger.load_state(con, "1500"))
            self.assertIsNone(s["merged"])
            self.assertIsNone(s["pr"])
            self.assertEqual(importer.drops(con, XE)["dropping"], 1)

    def test_a_row_id_or_a_pr_of_5000_digits_stops_nothing(self):
        for bad in ("9" * 5000, str(TOP + 1)):
            con, out = self.run_({"row": bad, "stage": 1, "release": "1.3.5"}, {"row": 1501, "stage": 7, "release": "1.3.5", "prs": [bad]}, {"row": 1502, "stage": 1, "release": "1.3.5"})
            self.assertEqual((out["imported"], [t for t, _ in out["rejected"]], [t for t, _ in out["no_full_evidence"]]), (2, [bad], ["1501"]))
            self.assertIn("is not a number", out["rejected"][0][1][0])
            self.assertEqual([r[0] for r in con.execute("SELECT ticket FROM tickets ORDER BY 1")], ["1501", "1502"])      # a row that cannot be imported leaves no half of itself

    def test_every_refused_row_is_named_by_its_text(self):
        twice = {"row": 1501, "stage": 1, "release": "1.3.5"}
        con, out = self.run_({"row": 1500, "stage": 9}, {"row": " 01500 ", "stage": 9}, twice, dict(twice, stage=2), {"row": "x", "stage": 1}, {"row": True, "stage": 1}, {"row": -4, "stage": 1},
                             {"row": 1.5, "stage": 1}, {"stage": 1}, "no row")
        self.assertEqual([t for t, _ in out["rejected"]], ["1500", "1500", "1501", "x", "True", "-4", "1.5", None, None])
        self.assertTrue(all(why for _, why in out["rejected"]))

    def test_the_importer_reads_the_row_ids_it_read(self):
        for r, t in ((1500, "1500"), (" 1500 ", "1500"), ("0150", "150"), (0, "0")):
            self.assertEqual(importer.check({"row": r, "stage": 1}), (t, []))
        for r in (True, None, -1, 1.0, "", "²", [1]):
            self.assertEqual(importer.check({"row": r, "stage": 1}), (None, [f"row id {r!r} is not a number"]))


class Cli(unittest.TestCase):
    def setUp(self):
        self.con = fresh()
        r = ledger.submit(self.con, {"ticket": "1500", "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
        self.assertEqual(r["status"], "accepted")

    def run_(self, *argv):
        lines = []
        try:
            rc = cli.main([*argv], con=self.con, engine=XE, out=lines.append, now=1000)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {str(e)[:120]!r}")
        return rc, "\n".join(lines)

    def keeper(self, data):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(data, f)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def setpr(self, n, data):
        return self.run_("setpr", "1500", n, "--by", "w", "--why", "t", "--keeper", self.keeper(data), "--apply")

    def test_setpr_takes_plain_digits_only(self):
        for n in NO_NUMBERS[:-2]:
            with self.subTest(n=n[:20]):
                self.assertEqual(self.setpr(n, {"open_prs": {"5": {"title": "Row 1500"}, "3": {"title": "Row 1500"}}}), (1, "REFUSED: row 1500: pr must be a number"))
        for n in NO_NUMBERS[-2:]:
            self.assertEqual(self.setpr(n, {}), (1, "REFUSED: row 1500: pr must be a number"))
        self.assertEqual(self.setpr("1600", {"open_prs": {"1600": {"title": "Row 1500"}}})[0], 0)
        self.assertEqual(view(ledger.load_state(self.con, "1500"))["ledger_pr"], 1600)

    def test_the_first_argument_is_a_row_number_in_plain_digits(self):
        for n in NO_NUMBERS:
            with self.subTest(n=n[:20]):
                self.assertEqual(self.run_("own", n, "cap", "--by", "w", "--apply"), (1, "REFUSED: first argument must be the row number"))
        self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", "--apply")[0], 0)

    def test_a_stage_is_typed_in_plain_digits(self):
        for n in NO_NUMBERS:
            with self.subTest(n=n[:20]):
                self.assertEqual(self.run_("correct", "1500", n, "--reason", "r", "--by", "w"), (1, "REFUSED: row 1500: stage must be a number 0..7"))
        for n in ("٠", "0_0", "+0"):      # the stage the row is at, written so: int() took it
            self.assertEqual(self.run_("correct", "1500", n, "--reason", "r", "--by", "w", "--pin", "--expires", "4000000000", "--apply"), (1, "REFUSED: row 1500: stage must be a number 0..7"))
        self.assertEqual(self.run_("correct", "1500", "8", "--reason", "r", "--by", "w"), (1, "REFUSED: row 1500: stage must be 0..7"))
        self.assertIn("stage 7 cannot be typed in", self.run_("correct", "1500", "7", "--reason", "r", "--by", "w")[1])
        self.assertIn("already at stage 0", self.run_("correct", "1500", "0", "--reason", "r", "--by", "w")[1])

    def test_an_expiry_is_whole_seconds_the_log_can_keep(self):
        for n in NO_NUMBERS:
            with self.subTest(n=n[:20]):
                rc, out = self.run_("correct", "1500", "0", "--reason", "r", "--by", "w", "--pin", "--expires", n, "--apply")
                self.assertEqual((rc, out), (1, "REFUSED: row 1500: --expires must be whole seconds, not %r" % n))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 1)
        self.assertEqual(self.run_("correct", "1500", "0", "--reason", "r", "--by", "w", "--pin", "--expires", "4000000000", "--apply")[0], 0)
        rc, out = self.run_("correct", "1500", "0", "--reason", "r", "--by", "w", "--pin", "--expires", "4000000000", "--apply")
        self.assertEqual((rc, "already applied" in out), (0, True), out)

    def test_keeper_data_with_a_pr_that_is_no_number_is_not_checked(self):
        for k in ("²", "1_600", "٣", "x", "9" * 5000):
            for where in ("open_prs", "closed_prs"):
                with self.subTest(k=k[:20], where=where):
                    rc, out = self.setpr("1600", {"open_prs": {"1600": {"title": "Row 1500"}}, **({where: {k: {"title": "Row 1500"}, "1600": {"title": "Row 1500"}}})})
                    self.assertEqual((rc, out), (1, "REFUSED: row 1500: Keeper data not readable, NOT CHECKED (%s)" % ("%r is not a PR number" % k)[:80]))
        self.assertIsNone(view(ledger.load_state(self.con, "1500"))["ledger_pr"])

    def test_the_retry_question_never_raises_on_a_number(self):
        """in_force is asked when the last command in the log has the same key: an order planted by another door can carry any argument."""
        ctx = {"pinned": {"reason": "r", "by": "w", "expires": 5}, "ledger_pr": 5}
        for n in NO_NUMBERS:
            with self.subTest(n=n[:20]):
                try:
                    self.assertFalse(cli.in_force("setpr", ["setpr", "1500", n], {}, ctx))
                    self.assertFalse(cli.in_force("correct", ["correct", "1500", "0"], {"reason": "r", "by": "w", "expires": n}, ctx))
                except ValueError as e:
                    self.fail(str(e)[:120])
        self.assertTrue(cli.in_force("setpr", ["setpr", "1500", "5"], {}, ctx))
        self.assertFalse(cli.in_force("setpr", ["setpr", "1500", "x"], {}, dict(ctx, ledger_pr=None)))      # no number asked for, none on the row: not the same thing
        self.assertTrue(cli.in_force("correct", ["correct", "1500", "0"], {"reason": "r", "by": "w", "expires": "5"}, ctx))
        self.assertFalse(cli.in_force("correct", ["correct", "1500", "0"], {"reason": "r", "by": "w"}, ctx))


class GateFiles(unittest.TestCase):
    """Two doors, the same numbers: validate() and the machine (a reload builds it as a start does)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        cls.eng = XEngine()

    @classmethod
    def tearDownClass(cls):
        cls.eng.close()
        shutil.rmtree(cls.dir, True)

    def doors(self, gate, **change):
        b = copy.deepcopy(ALL[gate])
        b.update(change)
        for g, body in {**ALL, gate: b}.items():
            (self.dir / f"{g}.json").write_text(json.dumps(body))
        try:
            self.eng.reload(self.dir)
            machine = ""
        except RuntimeError as e:
            machine = str(e).splitlines()[0]
        return rulesets.validate(b), machine

    def refused(self, gate, why, at, **change):
        with self.subTest(**change):
            problems, machine = self.doors(gate, **change)
            self.assertEqual(problems, why)
            self.assertIn(f"{gate}: {at}", machine)

    def taken(self, gate, **change):
        with self.subTest(**change):
            self.assertEqual(self.doors(gate, **change), ([], ""))

    def test_the_two_lists_of_clocks_are_one(self):
        self.assertEqual(set(CONFIG["timers"]), set(ALL["BUILDER"]["timers"]))
        self.assertEqual(set(CONFIG["timers"]), set(XE.config["timers"]))

    def test_a_clock_is_whole_hours_from_1(self):
        for k in CONFIG["timers"]:
            for v in (0, -1):
                self.refused("BUILDER", [f"timers.{k} must be whole hours from 1"], f"timers.{k} ", timers={**ALL["BUILDER"]["timers"], k: v})
            self.taken("BUILDER", timers={**ALL["BUILDER"]["timers"], k: 1})

    def test_a_clock_is_a_whole_number(self):
        for v in (True, False, "4", 4.5, None, [4]):
            self.refused("BUILDER", ["timers must be an object of whole hours"], "timers.check_every_h ", timers={**ALL["BUILDER"]["timers"], "check_every_h": v})
        for v in (None, [], "4", 4, True):
            self.refused("BUILDER", ["timers must be an object of whole hours"], "timers ", timers=v)

    def test_a_clock_nobody_reads_is_refused(self):
        for k in ("check_evry_h", "", "valueOf", "__proto__", "size"):
            self.refused("BUILDER", [f"timers.{k}: no clock has that name"], f"timers.{k}: ", timers={"check_every_h": 4, k: 4})
        self.refused("BUILDER", ["timers.x: no clock has that name", "timers.x must be whole hours from 1"], "timers.x: ", timers={"x": 0})
        self.taken("BUILDER", timers={"check_every_h": 4})                      # the others are the fallback's

    def test_the_clocks_of_any_gate_file_are_asked(self):
        self.refused("LINT", ["timers.check_every_h must be whole hours from 1"], "timers.check_every_h ", timers={"check_every_h": 0})

    def test_the_size_band_holds_numbers(self):
        why = ["size_band must have whole numbers normal_under and split_over"]
        for k in ("normal_under", "split_over"):
            for v in (True, False, "400", 1.5, None):
                self.refused("PT_MAP_CI", why, "size_band ", size_band={"normal_under": 400, "split_over": 800, k: v})
        for v in (None, [400, 800], 400, True, {"normal_under": 400}):
            self.refused("PT_MAP_CI", why, "size_band ", size_band=v)

    def test_the_size_band_goes_up_from_0(self):
        why = ["size_band must go up from 0: normal_under, then split_over"]
        for a, b in ((-1, 800), (-5, -1), (400, -1), (801, 800)):
            self.refused("PT_MAP_CI", why, "size_band ", size_band={"normal_under": a, "split_over": b})
        for a, b in ((400, 800), (800, 800), (0, 800), (0, 0)):
            self.taken("PT_MAP_CI", size_band={"normal_under": a, "split_over": b})

    def test_what_validate_takes_never_breaks_the_clock(self):
        """Why the clocks are asked: 0 made due() raise for a row in reads, and the sweep stopped there."""
        s = XT(4).s
        t = {**scheduler.file_timers(), "check_every_h": 1}
        self.assertTrue(scheduler.due("T", s, s["stage_since"] + 3600, timers=t))
        with self.assertRaises(ZeroDivisionError):
            scheduler.due("T", s, s["stage_since"] + 3600, timers={**t, "check_every_h": 0})
        self.assertTrue(rulesets.validate(dict(ALL["BUILDER"], timers={**t, "check_every_h": 0})))

    def test_the_shipped_files_are_taken_by_both(self):
        for g in ALL:
            self.taken(g)


if __name__ == "__main__":
    unittest.main()
