"""Box 9.5 of the build plan (docs/bifrost-2.0-build-plan-24-11.md:167): "Facts only: a failed check is recorded "not checked", never "no change"."
One test per 'not checked' site the triage of 26-11 lists (t-p9x/RESULT.md, 9.5): scheduler.py:194, :196, :333; cli.py:75, :223, :248, :273; importer.py:322, :335. Each drives the failure
(a look that finds no file, a database that cannot be opened, a machine that dies) and asserts the exact 'not checked' words, the exit code, that nothing is written, and that no line says
'no change', 'unchanged', 'OK', 'No activity' or another answer of a check that ran. A sweep over the code lists every 'no change' wording and fails on one inside an except handler.
LIMIT: scheduler.py:196 ('the logs are less than 3 h apart') cannot be reached by a failed look under the ruled hours (2 / 5 / 6): a look that fails is tried again at the next sweep, so a late
pair is always 3 h or more apart. It is driven here by a pair taken under other hours (collect_logs hours=2 / 4 / 6), a pair that cannot be judged, not a look that failed. The sweep is a word list
(below) over bifrost/*.py, xstate/*.mjs and run_tests.py: a 'no change' said in other words, or built from pieces at run time, is not found by it. Out of the listed sites and not asserted here:
importer.py:310 ('REFUSED: the copy could not be read', exit 2, without the words 'not checked') and readapi.py:296 (503 'the database cannot be read now')."""
import ast
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger, scheduler  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}
DECISIONS = ("STAGE_RETURN", "BUILD_NOT_CHECKED", "BUILD_STAYS", "BUILD_KEPT", "BUILDER_RELEASED")
SAID_OF_A_CHECK_THAT_RAN = re.compile(r"(?i:no change|unchanged|nothing (?:has )?changed|not changed|no activity|already applied|dry run|imported)|\bOK\b")
WORDING = re.compile(r"(?i)no changes?\b|unchanged|nothing (?:has )?changed|not changed|nothing to change")
NOT_FOUND = "the check failed: [Errno 2] No such file or directory"


def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def clean(test, lines):
    for x in lines:
        test.assertIsNone(SAID_OF_A_CHECK_THAT_RAN.search(x), x)


class Dies:
    """A machine that dies at its n-th decision (the xstate worker gone)."""
    versions = XE.versions

    def __init__(self, at, error=None):
        self.at, self.n, self.error = at, 0, error or RuntimeError("the xstate worker died")

    def decide(self, *a, **k):
        self.n += 1
        if self.n == self.at:
            raise self.error
        return XE.decide(*a, **k)

    def derive(self, *a, **k):
        return XE.derive(*a, **k)


# ---------------------------------------------------------------- scheduler

class Scheduler(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        t = XT(2)
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        self.since, self.first = t.s["stage_since"], len(t.log)

    def sweep(self, h, look, hours=None):
        scheduler.run_once(self.con, self.since + round(h * H), XE)
        scheduler.collect_logs(self.con, self.since + round(h * H), look, XE, hours=hours)

    def events(self, by):
        return [json.loads(r[0]) for r in self.con.execute("SELECT event FROM events WHERE signed_by=? AND seq>? ORDER BY seq", (by, self.first))]

    def decisions(self):
        return [(e["kind"], e.get("why") or e.get("reason") or e.get("line")) for e in self.events("Scheduler") if e["kind"] in DECISIONS]

    def snapshot(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])

    def said(self, why, h=6):
        nc = [x for _, _, x in scheduler.report_lines(self.con) if "NOT CHECKED" in x]
        self.assertEqual(nc, [f"ticket T: Head: build NOT CHECKED at {h} h ({why}); the build is not stopped, the decision is the Head's"])
        clean(self, [x for _, _, x in scheduler.report_lines(self.con)])
        self.assertEqual((self.snapshot()["context"]["stage"], self.con.execute("SELECT stage FROM tickets").fetchone()[0]), (2, 2))

    def test_scheduler_194_a_look_that_finds_no_file_is_log_1_missing_never_a_zero_log(self):
        def gone(_):
            raise FileNotFoundError(2, "No such file or directory")
        for h in range(1, 7):
            self.sweep(h, gone)
        logs = [e for e in self.events("CI") if e["kind"] == "BUILD_LOG"]
        self.assertEqual(logs, [{"kind": "BUILD_LOG", "taken": False, "reason": NOT_FOUND}] * 5)
        self.assertEqual([(l["taken"], l["text"], l["reason"]) for l in self.snapshot()["context"]["build_logs"]], [(False, "not checked", NOT_FOUND)] * 5)
        self.assertEqual(self.decisions(), [("BUILD_NOT_CHECKED", "log 1 is missing")])
        self.said("log 1 is missing")

    def test_scheduler_194_a_database_that_cannot_be_opened_at_the_second_look_is_log_2_missing(self):
        def unreadable(_):
            raise sqlite3.OperationalError("unable to open database file")
        for h in range(1, 7):
            self.sweep(h, (lambda _: dict(ZERO)) if h == 2 else unreadable)
        logs = [(e.get("taken"), e.get("reason")) for e in self.events("CI") if e["kind"] == "BUILD_LOG"]
        self.assertEqual(logs, [(None, None)] + [(False, "the check failed: unable to open database file")] * 2)      # the second log is owed from 5 h: looks at 5 h and 6 h
        self.assertEqual([l["text"] for l in self.snapshot()["context"]["build_logs"]], ["No activity"] + ["not checked"] * 2)
        self.assertEqual(self.decisions(), [("BUILD_NOT_CHECKED", "log 2 is missing")])
        self.said("log 2 is missing")

    def test_scheduler_196_a_pair_that_cannot_be_judged_is_not_checked_never_a_stop(self):
        """LIMIT (docstring): the pair is taken under the hours 2 / 4 / 6 and judged under the ruled 2 / 5 / 6."""
        for h in range(1, 7):
            self.sweep(h, lambda _: dict(ZERO), hours={2: [2, 4, 6]})
        self.assertEqual([l["at"] for l in self.snapshot()["context"]["build_logs"]], [2 * H, 4 * H])
        self.assertEqual(self.decisions(), [("BUILD_NOT_CHECKED", "the logs are less than 3 h apart")])
        self.said("the logs are less than 3 h apart")

    def test_scheduler_333_not_checked_is_said_once_and_nothing_else_is_said_while_the_look_is_dead(self):
        looks = iter([None, 7, None, {"taken": False}, None, None, None, None])      # could not be read; no fields; a refusal without words (the first look is owed at 2 h)
        for h in (1, 2, 3, 4, 5, 6, 7, 8, 9):
            self.sweep(h, lambda _: next(looks))
        reasons = [e["reason"] for e in self.events("CI") if e["kind"] == "BUILD_LOG"]
        self.assertEqual(reasons, ["the check could not be read", "the check gave int, not the fields of a log", "the check could not be read", "the check gave no reason in words",
                                   "the check could not be read", "the check could not be read", "the check could not be read", "the check could not be read"])
        self.assertRaises(StopIteration, next, looks)
        self.assertEqual(self.decisions(), [("BUILD_NOT_CHECKED", "log 1 is missing")])
        st = scheduler.view(self.snapshot())
        self.assertEqual([e["event"]["kind"] for e in scheduler.due("T", st, self.since + 9 * H) if e["event"]["kind"] in DECISIONS], [])
        self.said("log 1 is missing")


# ---------------------------------------------------------------- command line

def ticket(con, row="1500"):
    r = ledger.submit(con, {"ticket": row, "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
    assert r["status"] == "accepted", r
    return con


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.junk = self.dir / "junk.db"
        self.junk.write_text("this is not a database, it is a file of words\n" * 10)
        self.was = sha(self.junk)


class Cli(Tmp):
    def setUp(self):
        super().setUp()
        self.con = ticket(db.migrate(db.connect()))

    def run_(self, *argv, con=None, engine=XE):
        lines = []
        try:
            rc = cli.main(list(argv), con=con, engine=engine, out=lines.append, now=1000)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")
        clean(self, lines)
        return rc, lines

    def count(self):
        return self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def test_cli_75_a_keeper_file_that_is_not_there_is_not_checked(self):
        k = str(self.dir / "keeper-gone.json")
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                got = self.run_("setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", k, *apply, con=self.con)
                self.assertEqual(got, (1, ["REFUSED: row 1500: Keeper data not readable, NOT CHECKED (%s)" % ("[Errno 2] No such file or directory: %r" % k)[:80]]))
                self.assertEqual(self.count(), 1)

    def test_cli_223_a_database_that_cannot_be_opened_is_not_checked_exit_2(self):
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                got = self.run_("own", "1500", "cap", "--by", "w", "--db", str(self.junk), *apply)
                self.assertEqual(got, (2, ["database could not be opened, NOT CHECKED (file is not a database)"]))
                self.assertEqual((sha(self.junk), sorted(p.name for p in self.dir.iterdir())), (self.was, ["junk.db"]))

    def test_cli_248_a_machine_that_dies_at_the_question_is_not_checked_exit_2(self):
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", *apply, con=self.con, engine=Dies(1)),
                                 (2, ["the machine did not answer, NOT CHECKED (the xstate worker died): row 1500, nothing written"]))
                e = XEngine()
                self.addCleanup(e.close)
                e._p.kill()
                e._p.wait()
                rc, out = self.run_("own", "1500", "cap", "--by", "w", *apply, con=self.con, engine=e)
                self.assertEqual((rc, len(out), out[0].startswith("the machine did not answer, NOT CHECKED (the xstate worker died"), out[0].endswith("): row 1500, nothing written")), (2, 1, True, True), out)
                self.assertEqual((self.count(), self.con.in_transaction), (1, False))

    def test_cli_273_a_machine_that_dies_at_the_write_is_not_checked_exit_2(self):
        with mock.patch.object(ledger, "submit", side_effect=RuntimeError("the xstate worker died")):
            got = self.run_("own", "1500", "cap", "--by", "w", "--apply", con=self.con)
        self.assertEqual(got, (2, ["the machine did not answer, NOT CHECKED (the xstate worker died): row 1500, nothing written"]))
        self.assertEqual(self.count(), 1)


# ---------------------------------------------------------------- importer

class Importer(Tmp):
    ROWS = [{"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}, {"row": 10, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}]

    def setUp(self):
        super().setUp()
        self.rows = self.dir / "rows.json"
        self.rows.write_text(json.dumps(self.ROWS))

    def run_(self, *argv, engine=None):
        lines = []
        with mock.patch.object(importer, "XEngine", (lambda: engine) if engine else XEngine):
            try:
                rc = importer.main([str(self.rows), *argv], out=lines.append)
            except Exception as e:  # noqa: BLE001
                self.fail(f"a traceback, not an answer: {e!r}")
        clean(self, lines)
        return rc, lines

    def test_importer_322_a_database_that_cannot_be_opened_is_not_checked_exit_2(self):
        for apply in ((), ("--apply",)):
            with self.subTest(apply=apply):
                self.assertEqual(self.run_("--db", str(self.junk), *apply), (2, ["REFUSED: the database could not be opened, NOT CHECKED (file is not a database)"]))
                self.assertEqual((sha(self.junk), sorted(p.name for p in self.dir.iterdir())), (self.was, ["junk.db", "rows.json"]))

    def test_importer_335_a_machine_that_stops_is_not_checked_and_says_what_was_stored(self):
        for apply, stored in (((), 0), (("--apply",), 2)):
            with self.subTest(apply=apply):
                f = self.dir / ("new-%d.db" % len(apply))
                self.assertEqual(self.run_("--db", str(f), *apply, engine=Dies(3)), (2, ["REFUSED: the import stopped, NOT CHECKED: %d events were stored (the xstate worker died)" % stored]))
                self.assertEqual(f.exists(), bool(apply))
                if apply:
                    con = sqlite3.connect(f)
                    self.addCleanup(con.close)
                    self.assertEqual(con.execute("SELECT count(*) FROM events").fetchone()[0], 2)


# ---------------------------------------------------------------- sweep

REVIEWED = {      # every 'no change' wording of the code today, read one by one (26-11): none follows a failed check
    ("bifrost/cli.py", 'raise Refused("row %s is already at stage %d, nothing to change" % (row, st))'),      # after the row was read: the stage typed is the stage it has
    ("bifrost/db.py", '"""Apply, in name order, every *.sql of the folder that this file does not have yet; the names applied are kept in schema_migrations, so a saved file opens again unchanged.'),
    ("bifrost/importer.py", 'shows as 6 and the old 8 Released as 7; stages 0 to 4 are unchanged. The ROW keeps the old ledger\'s ids (0 to 8): they are kept on the import side."""'),
    ("bifrost/lint.py", '"""The event an edit is, by the ruleset: None (no change at all), HEADER_EDITED (only unhashed text changed: voids nothing),'),
    ("xstate/core.mjs", 'ISSUE_OBSERVED(s, by, e, ts, rs) {                                                            // 4.5: what GitHub said of the issue; a look that failed is not an event ("not checked" is never "no change")'),
}


def code_files():
    return sorted([*ROOT.glob("bifrost/*.py"), *ROOT.glob("xstate/*.mjs"), ROOT / "run_tests.py"])


class Sweep(unittest.TestCase):
    def test_no_change_wording_is_only_where_it_was_read_and_never_in_an_except_handler(self):
        hits = {(str(f.relative_to(ROOT)), x.strip()) for f in code_files() for x in f.read_text().splitlines() if WORDING.search(x)}
        self.assertEqual(hits - REVIEWED, set(), "a new 'no change' wording: read it, and if it follows a failed check it is a finding")
        self.assertEqual(REVIEWED - hits, set())
        for f in ROOT.glob("bifrost/*.py"):
            text = f.read_text()
            lines = text.splitlines()
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.ExceptHandler):
                    for n in range(node.lineno, max(getattr(x, "end_lineno", x.lineno) for x in node.body) + 1):
                        self.assertIsNone(WORDING.search(lines[n - 1]), f"{f.name}:{n} says 'no change' after a failed check: {lines[n - 1].strip()}")

    def test_the_words_of_the_sites_are_not_checked(self):
        """The nine sites still say it, in the code itself (a reworded site is read again). And the three of Lang's tick read F1 (Lang-tick-9.5-3c02ec9-26-11.md: scheduler.py:301,
        cli.py:141, core.mjs:659; driven in test_9_5b_26_11): the two that share a line with other words are found by a piece of the line, each on exactly one line."""
        sites = {                                                                            # each site by its own words, not its line number (other changes move lines)
            "scheduler.py": ['return "not checked", "log 2 is missing" if c else "log 1 is missing"',
                             'return "not checked", f"the logs are less than {sh[1] - sh[0]} h apart"',
                             'elif verdict == "not checked" and "not checked" not in told:'],
            "cli.py": ['raise Refused("Keeper data not readable, NOT CHECKED (%s)" % str(e)[:80])',
                       'raise Refused("Keeper data not given (--keeper FILE), NOT CHECKED")',
                       'raise Refused("PR %d is not in the Keeper data (open_prs/closed_prs): NOT CHECKED" % n)',      # Lang tick read 9.5 on 6a3ee89 F1 (cli.py:152), driven in test_9_5b_26_11 (added 26-11 11:25)
                       'out("database could not be opened, NOT CHECKED (%s)" % str(e)[:120])',
                       'out("the machine did not answer, NOT CHECKED (%s): row %s, nothing written" % (str(e)[:120], row))'],
            "importer.py": ['out("REFUSED: the database could not be opened, NOT CHECKED (%s)" % str(e)[:120])',
                            'out("REFUSED: the import stopped, NOT CHECKED: %d events were stored (%s)" % (len(stored) if apply else 0, str(e)[:120]))'],
        }
        counts = {'out("the machine did not answer, NOT CHECKED (%s): row %s, nothing written" % (str(e)[:120], row))': 2}      # cli.py has this site twice (was :248 and :273)
        for name, wanted in sites.items():
            lines = [x.strip() for x in (ROOT / "bifrost" / name).read_text().splitlines()]
            for w in wanted:
                self.assertEqual(lines.count(w), counts.get(w, 1), f"{name}: {w}")
                self.assertRegex(w, r"(?i)not checked", w)
                self.assertIsNone(SAID_OF_A_CHECK_THAT_RAN.search(w), w)
        pieces = {"bifrost/scheduler.py": 'event=_not_checked(f"the check could not be recorded: {_said(e)}")',
                  "xstate/core.mjs": 'log.text = log.unknown ? "not checked: the branch, no push time" :'}
        for name, w in pieces.items():
            self.assertEqual(sum(w in x for x in (ROOT / name).read_text().splitlines()), 1, f"{name}: {w}")
            self.assertRegex(w, r"(?i)not[ _]checked", w)
            self.assertIsNone(SAID_OF_A_CHECK_THAT_RAN.search(w), w)


if __name__ == "__main__":
    unittest.main()
