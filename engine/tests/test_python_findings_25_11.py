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
from bifrost import cli, db, envelope, ledger, rulesets, scheduler  # noqa: E402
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
