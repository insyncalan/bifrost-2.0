"""25-11: the doors of the command line, the importer and the read API on input of another shape: an answer and an exit code (0 to 3), never a traceback, and nothing silent.
ledger-rewrite-plan 3.6: nothing silent. 3.7 (line 49): a failed read is recorded as "not checked". readapi: GET only, any other method is 405. Importer: a row that cannot be imported is REJECTED, never skipped silently;
dry run by default: it says what --apply will say.
LIMITS, each a decision no document names: a file saved under the old numbering is refused where it holds a stage that does not exist, its other rows are not (an old 7 reads as today's 7); a pin that is no object is
REJECTED with its reason since DECISIONS 36 (Jarvis 26-11 08:06; was: imported as the machine takes it and listed as a mismatch); a row OBJECT that names one of its fields twice keeps the last."""
import contextlib
import hashlib
import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger, readapi  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import XE  # noqa: E402

TS = 1_700_000_000
OLD_FILE = ROOT.parent / "data-out" / "import-1.3.db"
COPY = ROOT.parent / "data" / "ledger-copy-24-11.json"
BASE = {"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}


def fresh():
    return db.migrate(db.connect())


def sha(f):
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()


def start(*argv, cwd):
    return subprocess.Popen([sys.executable, "-W", "ignore", "-m", *argv], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env=dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1"))


def end(p, seconds):
    """-> (exit, first line, all of it) of a command that ends by itself; one that does not is killed and says so."""
    try:
        text = p.communicate(timeout=seconds)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return "did not end in %d s" % seconds, "", ""
    return p.returncode, text.split("\n")[0], text


def three_migrations(f):
    with contextlib.closing(db.connect(f)) as con:
        for m in sorted(db.MIGRATIONS.glob("*.sql"))[:3]:
            con.executescript(m.read_text())


class Dies:
    """A machine that stops at the n-th question."""

    def __init__(self, at, error):
        self.at, self.n, self.error, self.versions = at, 0, error, XE.versions

    def ask(self, what, *a, **k):
        self.n += 1
        if self.n == self.at:
            raise self.error
        return what(*a, **k)

    def decide(self, *a, **k):
        return self.ask(XE.decide, *a, **k)

    def derive(self, *a, **k):
        return self.ask(XE.derive, *a, **k)


def ticket(con, row="1500"):
    r = ledger.submit(con, {"ticket": row, "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
    assert r["status"] == "accepted", r
    return con


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)

    def file(self, name, text):
        (self.dir / name).write_text(text)
        return str(self.dir / name)


class Cli(Tmp):
    def setUp(self):
        super().setUp()
        self.con = ticket(fresh())

    def run_(self, *argv, engine=XE):
        lines = []
        try:
            rc = cli.main(list(argv), con=self.con, engine=engine, out=lines.append, now=1000)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")
        return rc, "\n".join(lines)

    def setpr(self, n, data, *more):
        return self.run_("setpr", "1500", n, "--by", "w", "--why", "t", "--keeper", self.file("k.json", json.dumps(data)), *more)

    GOOD = {"title": "Row 1500: x"}


class Keeper(Cli):
    def test_a_keeper_entry_of_another_shape_is_not_checked(self):
        for bad in (None, 5, "Row 1500", ["Row 1500"], [], True, {"title": 1500}, {"title": 0}, {"title": True}, {"title": ["Row 1500"]}, {"title": {"a": "Row 1500"}}, {"title": "Row 1500", "body": 5},
                    {"title": "Row 1500", "body": ["b"]}, {"title": "other", "body": ["Row 1500"]}):
            for where in ("open_prs", "closed_prs"):
                for apply in ((), ("--apply",)):
                    with self.subTest(bad=bad, where=where, apply=apply):
                        rc, out = self.setpr("1600", {where: {"1600": bad}}, *apply)
                        self.assertEqual((rc, out), (1, "REFUSED: row 1500: Keeper data not readable, NOT CHECKED (PR 1600 is not an object with a title and a body of text)"))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 1)

    def test_so_is_the_entry_of_the_old_pr(self):
        self.assertEqual(self.setpr("1600", {"open_prs": {"1600": self.GOOD}}, "--apply")[0], 0)
        for bad in (None, 5, "x", [1], {"title": 7}):
            rc, out = self.setpr("1601", {"open_prs": {"1601": self.GOOD}, "closed_prs": {"1600": bad}}, "--apply")
            self.assertEqual((rc, "NOT CHECKED (PR 1600 is not" in out), (1, True), (bad, out))
        self.assertEqual(view(ledger.load_state(self.con, "1500"))["ledger_pr"], 1600)

    def test_a_list_of_prs_or_no_object_at_all_is_not_checked(self):
        for data in ([], 5, None, "x", {"open_prs": [self.GOOD]}, {"open_prs": ["1600"]}, {"closed_prs": 5}, {"open_prs": "1600"}):
            rc, out = self.setpr("1600", data)
            self.assertEqual((rc, "NOT CHECKED" in out), (1, True), (data, out))

    def test_what_the_keeper_writes_is_read_as_before(self):
        for e in (self.GOOD, {"title": "Row 1500", "body": None}, {"title": None, "body": "row 1500"}, {"body": "row 1500"}, {"title": "", "body": "row 1500", "number": 1600, "draft": False, "labels": []}):
            rc, out = self.setpr("1600", {"open_prs": {"1600": e}, "closed_prs": {"7": {"title": "y", "merged_at": None}, "8": {}}})
            self.assertEqual((rc, out.startswith("DRY RUN")), (0, True), out)
        rc, out = self.setpr("1600", {"open_prs": {"1600": {"title": None}}})
        self.assertEqual((rc, out), (1, "REFUSED: row 1500: PR 1600 does not name row 1500 (Keeper title/body: '')"))

    def test_an_entry_of_another_pr_stops_nothing(self):
        for other in (None, 5, False, "x", [1], {"title": 7}, {"title": "z", "body": []}):
            for where in ("open_prs", "closed_prs"):
                with self.subTest(other=other, where=where):
                    data = {"open_prs": {"1600": self.GOOD}, "closed_prs": {}}
                    data[where]["7"] = other
                    rc, out = self.setpr("1600", data)
                    self.assertEqual((rc, out.startswith("DRY RUN row 1500 setpr: pr None -> 1600")), (0, True), out)
        self.assertEqual(self.setpr("1600", {"open_prs": {"1600": self.GOOD}}, "--apply")[0], 0)
        for bad in (None, 5, {"title": 7}):                                                    # the row's present PR is one the command uses, in either list
            for where in ("open_prs", "closed_prs"):
                data = {"open_prs": {"1601": self.GOOD}, "closed_prs": {}}
                data[where]["1600"] = bad
                self.assertIn("NOT CHECKED (PR 1600 is not", self.setpr("1601", data)[1])
        rc, out = self.setpr("1601", {"open_prs": {"1601": self.GOOD}, "closed_prs": {"1600": {"title": "y", "merged_at": None}, "7": None}})
        self.assertEqual((rc, out.startswith("DRY RUN row 1500 setpr: pr 1600 -> 1601")), (0, True), out)

    def test_the_rule_on_the_keys_is_as_before(self):
        for key in ("x", "1_0", "", "-1", "1.0"):
            rc, out = self.setpr("1600", {"open_prs": {"1600": self.GOOD}, "closed_prs": {key: {"title": "y"}}})
            self.assertEqual((rc, out), (1, "REFUSED: row 1500: Keeper data not readable, NOT CHECKED (%r is not a PR number)" % key))


class DryRun(Tmp):
    """O3: a dry run of a command makes no file and changes none."""

    def run_(self, *argv, f="l.db", con=None):
        lines = []
        try:
            return cli.main(["own", "1500", "cap", "--by", "w", "--db", str(self.dir / f), *argv], con=con, engine=XE, out=lines.append, now=1000), "\n".join(lines)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")

    def there(self):
        return sorted(p.name for p in self.dir.iterdir())

    def test_a_file_that_is_not_there_is_exit_2_and_is_not_made(self):
        for f in ("typo.db", "no/typo.db", "a?b.db"):
            rc, out = self.run_(f=f)
            self.assertEqual((rc, out.startswith("database could not be opened, NOT CHECKED ("), self.there()), (2, True, []), out)

    def test_nobody_takes_the_file_between_the_look_and_the_copy(self):
        """The copy would wait for a lock without end: the read lock of the look is kept."""
        f, got = str(self.dir / "l.db"), []
        ticket(db.migrate(db.connect(f)))

        class Con(sqlite3.Connection):
            def backup(self, target):
                with contextlib.closing(sqlite3.connect(f, isolation_level=None, timeout=0)) as other:
                    try:
                        other.execute("BEGIN EXCLUSIVE")
                        got.append("taken")
                    except sqlite3.OperationalError as e:
                        got.append(str(e))
                super().backup(target)
        with mock.patch.object(readapi, "open_readonly", lambda path: sqlite3.connect(path, factory=Con)):
            self.assertEqual((self.run_()[0], got), (0, ["database is locked"]))

    def test_a_file_is_not_migrated(self):
        for name, make in (("e.db", lambda f: Path(f).write_text("")), ("o.db", three_migrations)):
            make(str(self.dir / name))
            was = sha(self.dir / name)
            self.assertEqual(self.run_(f=name), (1, "REFUSED: row 1500 is not in the ledger"))     # asked of a copy that has every table
            self.assertEqual((sha(self.dir / name), self.there()), (was, [name]))
            (self.dir / name).unlink()

    def test_it_says_what_apply_then_does(self):
        for name in ("l.db", "a?b#c%20 d.db"):
            f = str(self.dir / name)
            ticket(db.migrate(db.connect(f)))
            was = sha(f)
            rc, out = self.run_(f=name)
            self.assertEqual((rc, out[:29], sha(f)), (0, "DRY RUN row 1500 own: owner  ", was), out)
            self.assertEqual(self.run_("--apply", f=name), (0, "OK row 1500 own: owner  -> cap"))
            self.assertIn("already applied", self.run_(f=name)[1])
        self.assertEqual(self.there(), ["a?b#c%20 d.db", "l.db"])

    def test_a_last_event_that_cannot_be_read_is_exit_2(self):
        """O7."""
        class Con:
            def __init__(self, con):
                self.con = con

            def execute(self, sql, *a):
                if "order_ref LIKE" in sql:
                    raise sqlite3.OperationalError("database is locked")
                return self.con.execute(sql, *a)
        for apply in ((), ("--apply",)):
            rc, out = self.run_(*apply, con=Con(ticket(fresh())))
            self.assertEqual((rc, out), (2, "database could not be opened, NOT CHECKED (database is locked)"))


class DeadWorker(Cli):
    """2 is the code of 'NOT CHECKED' (a machine that does not build at the start has it already)."""

    class Dies:
        versions = XE.versions

        def __init__(self, at, error):
            self.at, self.n, self.error = at, 0, error

        def decide(self, *a, **k):
            self.n += 1
            if self.n == self.at:
                raise self.error
            return XE.decide(*a, **k)

    def test_a_killed_worker_is_exit_2_and_the_next_command_works(self):
        for apply in ((), ("--apply",)):
            e = XEngine()
            self.addCleanup(e.close)
            e._p.kill()
            e._p.wait()
            rc, out = self.run_("own", "1500", "cap", "--by", "w", *apply, engine=e)
            self.assertEqual((rc, out.startswith("the machine did not answer, NOT CHECKED (the xstate worker died"), self.con.execute("SELECT count(*) FROM events").fetchone()[0]), (2, True, 1), out)
            self.assertIn("nothing written", out)
            self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", engine=e)[0], 0)

    def test_a_worker_that_dies_at_the_write_or_cannot_start_is_exit_2_and_nothing_is_written(self):
        for at in (1, 2):
            for err in (RuntimeError("the xstate worker died"), FileNotFoundError("node")):
                with self.subTest(at=at, err=err):
                    rc, out = self.run_("own", "1500", "cap", "--by", "w", "--apply", engine=self.Dies(at, err))
                    self.assertEqual((rc, out), (2, f"the machine did not answer, NOT CHECKED ({err}): row 1500, nothing written"))
                    self.assertEqual((self.con.execute("SELECT count(*) FROM events").fetchone()[0], self.con.in_transaction), (1, False))
        self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", "--apply")[0], 0)

    def test_a_refusal_of_the_machine_is_still_1(self):
        self.assertEqual(self.run_("own", "1500", "nobody", "--by", "w")[0], 1)


class Verify(unittest.TestCase):
    def imp(self, *rows, append=False):
        self.con = getattr(self, "con", None) if append else fresh()
        return importer.import_rows(self.con, list(rows), "c.json", TS, XE, append=True)

    def ver(self, *rows):
        try:
            return importer.verify(self.con, list(rows), XE)
        except Exception as e:  # noqa: BLE001
            self.fail(f"the replay check ended with an error, after the rows were written: {e!r}")

    def test_a_pin_stage_of_another_shape_stops_nothing(self):
        for st in ([2], {}, [], {"a": 1}, "2", 2.5, True, 99):
            with self.subTest(stage=st):
                row = dict(BASE, pin={"by": "w", "reason": "k", "stage": st, "ts": 5})
                self.assertEqual(self.imp(row, dict(BASE, row=10))["imported"], 2)
                v = self.ver(row, dict(BASE, row=10))
                self.assertEqual((v["rebuilt_equal"], v["mismatches"]), (True, []))                     # stored as it stands: it reads back as it was
                self.assertEqual(self.ver(dict(row, pin=dict(row["pin"], stage=[3])), dict(BASE, row=10))["mismatches"], [("9", "pin.stage", [3], st)])

    def test_the_old_ids_of_a_pin_are_still_read_as_todays(self):
        for old, now in ((5, 4), (6, 4), (7, 6), (8, 7), (2, 2)):
            row = dict(BASE, stage=old, pin={"by": "w", "reason": "k", "stage": old, "ts": 5})
            self.imp(row)
            self.assertEqual(([m for m in self.ver(row)["mismatches"] if m[1] != "stage"], view(ledger.load_state(self.con, "9"))["pinned"]["stage"]), ([], now))
        for old, now in ((6, 5), (7, 6), (8, 7)):
            row = dict(BASE, pin={"by": "w", "reason": "k", "stage": old, "ts": 5})
            self.imp(row)
            self.assertEqual((self.ver(row)["mismatches"], view(ledger.load_state(self.con, "9"))["pinned"]["stage"]), ([], now))

    def test_a_release_that_is_no_text_stops_nothing_and_is_listed(self):
        good = dict(BASE, stage=8, pr=5, tagged=True)
        for rel in (1.3, 5, True, ["1.3.3"], {"a": 1}):
            with self.subTest(release=rel):
                self.imp(good)
                bad = dict(good, release=rel)
                self.assertEqual(self.imp(bad, append=True)["skipped"][0][0], "9")
                self.assertIn(("9", "release", rel, "1.3.3"), self.ver(bad)["mismatches"])
                for pr in (5, ""):
                    facts, why = importer.evidence_for(dict(bad, pr=pr))
                    self.assertEqual([f["kind"] for f in facts], ["MERGE_FACT_IMPORTED"] if pr else [], (pr, why))
        self.imp(good)
        self.assertEqual(self.ver(good)["mismatches"], [])
        self.assertEqual([f["kind"] for f in importer.evidence_for(dict(good, pr=""))[0]], ["MERGE_FACT_IMPORTED", "RELEASE_FACT_IMPORTED"])

    def test_a_pin_that_is_no_object_is_a_mismatch(self):
        for pin in ("yes", 5, True, ["k"], 2.5):
            with self.subTest(pin=pin):
                row = dict(BASE, pin=pin)
                why = "the pin is not an object (%r): a pin is imported only as an object with its reason (DECISIONS 36)" % (pin,)
                self.assertEqual(self.imp(row)["rejected"], [("9", [why])])      # moved with DECISIONS 36 (Jarvis 26-11 08:06): was imported (the machine's pin, reason "")
                mm = self.ver(row)["mismatches"]
                self.assertEqual(mm, [(9, "row", why, "never imported")])      # moved with DECISIONS 36 (Jarvis 26-11 08:06): was [m[:3] for m in mm] == [("9", "pin", pin)]
                self.assertIsNone(ledger.load_state(self.con, "9"))      # moved with DECISIONS 36 (Jarvis 26-11 08:06): was mm[0][3] == view(ledger.load_state(self.con, "9"))["pinned"]
        for pin in (None, "", 0, False):
            row = dict(BASE, pin=pin)
            self.imp(row)
            self.assertEqual(self.ver(row)["mismatches"], [], pin)


class Twice(Tmp):
    def imp(self, *rows):
        self.con = fresh()
        return importer.import_rows(self.con, list(rows), "c.json", TS, XE)

    WHY = ["the same row number appears twice with different contents"]

    def test_a_row_that_was_skipped_was_still_seen(self):
        for rel in ("none", "", None, "backlog", 1.3):
            for a, b in ((dict(BASE, release=rel), BASE), (dict(BASE, release=rel), dict(BASE, release=rel, title="other"))):
                out = self.imp(a, b)
                self.assertEqual(([t for t, _ in out["skipped"]], out["rejected"], out["imported"]), (["9"], [("9", self.WHY)], 0), (a, b))
        out = self.imp(BASE, dict(BASE, release="none"))
        self.assertEqual((out["imported"], out["rejected"], out["skipped"]), (1, [("9", self.WHY)], []))

    def test_the_same_row_twice_with_the_same_contents_is_as_before(self):
        out = self.imp(BASE, dict(BASE))
        self.assertEqual((out["imported"], out["duplicate"], out["rejected"]), (1, 1, []))
        out = self.imp(dict(BASE, release="none"), dict(BASE, release="none"))
        self.assertEqual((out["rejected"], len(out["skipped"])), ([], 2))

    def test_a_key_that_is_there_twice_is_two_rows(self):
        a, b = {"stage": 1, "release": "1.3"}, {"stage": 3, "release": "1.3"}
        text = '{"9": %s, "10": %s, "9": %s}' % tuple(json.dumps(x) for x in (a, a, b))
        rows = importer.load_rows(self.file("c.json", text))
        self.assertEqual([(r["row"], r["stage"]) for r in rows], [("9", 1), ("10", 1), ("9", 3)])      # in the order of the copy, none lost
        out = self.imp(*rows)
        self.assertEqual((out["imported"], out["rejected"]), (2, [("9", self.WHY)]))
        rows = importer.load_rows(self.file("c.json", '{"9": %s, "9": %s}' % (json.dumps(a), json.dumps(a))))
        self.assertEqual((len(rows), self.imp(*rows)["duplicate"]), (2, 1))

    def test_a_copy_without_one_is_read_as_before(self):
        for data in ([BASE, "x"], {"9": {"stage": 1}, "8": {"row": 7, "stage": 2}, "7": "x"}, [], {}):
            want = data if isinstance(data, list) else [dict(v, row=v.get("row", k)) if isinstance(v, dict) else v for k, v in data.items()]
            self.assertEqual(importer.load_rows(self.file("c.json", json.dumps(data))), want)
        for text in ("5", '"x"', "null", "{"):
            with self.assertRaises(ValueError):
                importer.load_rows(self.file("c.json", text))


class Command(Tmp):
    def setUp(self):
        super().setUp()
        self.db = str(self.dir / "n.db")
        self.cwd = os.getcwd()
        os.chdir(self.dir)                                                                     # a file made by mistake lands here, and is found
        self.addCleanup(os.chdir, self.cwd)

    def main(self, *argv):
        lines = []
        try:
            return importer.main(list(argv), out=lines.append), lines
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")

    def copy(self, *rows):
        return self.file("c.json", json.dumps(list(rows)))

    def there(self):
        return sorted(p.name for p in self.dir.iterdir())

    def test_a_wrong_command_line_is_refused_and_writes_nothing(self):
        c = self.copy(BASE)
        for argv, why in ((("--db",), "--db needs a value"), (("--apply", "--db"), "--db needs a value"), (("--db", "--apply"), "--db needs a value"), (("--db", "", "--apply"), "--db needs a value"),
                          (("--db", self.db, "--aply"), "unknown argument --aply"), (("--db", self.db, "--apply", "--dry-run"), "unknown argument --dry-run"), (("--db=" + self.db, "--apply"), "unknown argument --db="),
                          (("--db", self.db, "--apply", "other.json"), "unknown argument other.json"), (("-x",), "unknown argument -x")):
            with self.subTest(argv=argv):
                rc, lines = self.main(c, *argv)
                self.assertEqual((rc, lines[0].startswith("REFUSED: " + why), self.there()), (1, True, ["c.json"]), lines)
        self.assertEqual(self.main()[0], 1)
        self.assertEqual(self.main("--apply")[0], 1)
        for argv in (("--db", self.db, "--apply"), ("--append", "--apply", "--db", self.db), ("--db", self.db)):
            self.main(c, *argv)
        self.assertEqual((self.main(c, "--apply", "--append", "--db", self.db)[0], self.there()), (0, ["c.json", "n.db"]))

    def test_a_database_that_cannot_be_opened_is_exit_2(self):
        c = self.copy(BASE)
        text = self.file("text.db", "this is no database, it is a text of some length" * 40)
        for f, apply in ((str(self.dir / "no" / "x.db"), ("--apply",)), (str(self.dir), ("--apply",)), (text, ("--apply",)), (text, ("--apply", "--append")), (text, ()), (text, ("--append",)), (str(self.dir), ()), ("n" * 300, ()), ("n" * 300, ("--apply",))):
            with self.subTest(f=f, apply=apply):
                rc, lines = self.main(c, "--db", f, *apply)
                self.assertEqual((rc, lines[0].startswith("REFUSED: the database could not be opened, NOT CHECKED (")), (2, True), lines)
        self.assertTrue(Path(text).read_text().startswith("this is no"))

    def report(self, lines):
        return [x.replace("IMPORTED ", "DRY RUN ", 1) if x.startswith("IMPORTED ") else x for x in lines if not x.startswith("Nothing written")]

    def same(self, c, *argv):
        """The dry run says what --apply then says, and leaves every byte of the file. -> (exit, the dry run's lines)."""
        f = Path(self.db)
        was = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None
        dry = self.main(c, "--db", self.db, *argv)
        self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None, was, "a dry run writes nothing")
        done = self.main(c, "--db", self.db, "--apply", *argv)
        self.assertEqual((dry[0], self.report(dry[1])), (done[0], self.report(done[1])))
        return dry

    def test_the_dry_run_says_what_apply_says(self):
        c = self.copy(BASE, dict(BASE, row=10))
        rc, lines = self.same(c)                                                               # no file yet
        self.assertEqual((rc, lines[-1]), (0, "Nothing written; add --apply to write %s." % self.db))
        rc, lines = self.same(c)                                                               # it holds events now
        self.assertEqual((rc, lines[0][:8]), (1, "REFUSED:"))
        rc, lines = self.same(c, "--append")
        self.assertIn("2 rows read: 0 imported, 2 duplicate, 0 rejected", lines[0])
        c = self.copy(dict(BASE, owner="hill"), dict(BASE, row=10), dict(BASE, row=11))
        rc, lines = self.same(c, "--append")
        self.assertIn("3 rows read: 2 imported, 1 duplicate, 0 rejected", lines[0])
        self.assertIn("HAND-OVER EFFECT: 3 imported rows", lines[-2])
        ledger.submit(db.connect(self.db), {"ticket": "9", "event": {"kind": "BODY_EDITED", "hash": "v7", "points": ["AP1"]}, "signed_by": "FDE", "order_ref": "e", "ts": TS + 5}, XE)
        rc, lines = self.same(self.copy(dict(BASE, owner="stark")), "--append")                  # the machine refuses it: gate evidence of our own
        self.assertEqual((rc, any(x.startswith("  REJECTED row 9:") for x in lines)), (1, True), lines)

    def test_a_dry_run_on_an_empty_file_and_on_a_name_with_odd_letters(self):
        for name in ("e.db", "a?b#c%20 d.db"):
            self.db = self.file(name, "")
            rc, lines = self.same(self.copy(BASE))
            self.assertEqual((rc, "1 rows read: 1 imported" in lines[0]), (0, True), lines)
            self.assertEqual(self.same(self.copy(BASE), "--append")[0], 0)

    def test_a_dry_run_on_a_stored_file_that_is_not_migrated(self):
        con = db.connect(self.db)
        for m in sorted(db.MIGRATIONS.glob("*.sql"))[:3]:
            con.executescript(m.read_text())
        con.close()
        rc, lines = self.same(self.copy(BASE), "--append")
        self.assertEqual((rc, "1 rows read: 1 imported" in lines[0]), (0, True), lines)

    @unittest.skipUnless(OLD_FILE.exists() and COPY.exists(), "the import of 24-11 is not on this box")
    def test_a_dry_run_on_the_import_of_24_11_as_it_is_stored(self):
        shutil.copy(OLD_FILE, self.db)
        rc, lines = self.same(str(COPY), "--append")
        self.assertIn("253 rows read: 0 imported, 253 duplicate, 0 rejected", lines[0])

    def stored(self, f=None):
        with contextlib.closing(db.connect(f or self.db)) as con:
            return con.execute("SELECT count(*) FROM events").fetchone()[0]

    def machine(self, e):
        p = mock.patch.object(importer, "XEngine", e)
        p.start()
        self.addCleanup(p.stop)

    def lock(self, kind):
        con = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(con.close)
        con.execute("BEGIN " + kind)
        return con

    def test_a_file_another_process_holds_ends_at_the_timeout(self):
        """F1: the dry run of an import and of a command, beside --apply."""
        c = self.copy(BASE)
        self.assertEqual(self.main(c, "--db", self.db, "--apply")[0], 0)
        self.lock("EXCLUSIVE")
        imp = ("bifrost.importer", c, "--db", self.db, "--append")
        ps = [start(*imp, cwd=self.dir), start(*imp, "--apply", cwd=self.dir), start("bifrost.cli", "own", "9", "hill", "--by", "w", "--db", self.db, cwd=self.dir)]
        got = [end(p, 25) for p in ps]
        self.assertEqual([(g[0], g[1]) for g in got], [(2, "REFUSED: the database could not be opened, NOT CHECKED (database is locked)")] * 2 + [(2, "database could not be opened, NOT CHECKED (database is locked)")], got)

    def test_a_write_that_another_process_holds_is_exit_2(self):
        """O2."""
        c = self.copy(BASE)
        self.machine(lambda: XE)
        self.assertEqual(self.main(c, "--db", self.db, "--apply")[0], 0)
        con, n = self.lock("IMMEDIATE"), self.stored()
        c = self.copy(BASE, dict(BASE, row=10))
        rc, lines = self.main(c, "--db", self.db, "--append", "--apply")
        self.assertEqual((rc, lines), (2, ["REFUSED: the import stopped, NOT CHECKED: 0 events were stored (database is locked)"]))
        con.execute("ROLLBACK")
        self.assertEqual(self.stored(), n)
        self.assertEqual(self.main(c, "--db", self.db, "--append", "--apply")[0], 0)

    def test_a_machine_that_does_not_answer_is_exit_2_and_says_what_was_stored(self):
        """O1: the questions of two new rows are 4 decides, then verify's 4, then its 2 derives (drops)."""
        c = self.copy(BASE, dict(BASE, row=10))
        for err in (RuntimeError("the xstate worker died: x"), FileNotFoundError("node")):
            for at, n in ((1, 0), (2, 1), (3, 2), (4, 3), (5, 4), (8, 4), (9, 4)):
                with self.subTest(at=at, err=err):
                    self.db = str(self.dir / ("%d%s.db" % (at, type(err).__name__)))
                    e = Dies(at, err)
                    self.machine(lambda: e)
                    rc, lines = self.main(c, "--db", self.db)                                    # the dry run stores nothing
                    self.assertEqual((rc, lines, os.path.exists(self.db)), (2, ["REFUSED: the import stopped, NOT CHECKED: 0 events were stored (%s)" % err], False))
                    e.n = 0
                    rc, lines = self.main(c, "--db", self.db, "--apply")
                    self.assertEqual((rc, lines), (2, ["REFUSED: the import stopped, NOT CHECKED: %d events were stored (%s)" % (n, err)]))
                    self.assertEqual(self.stored(), n)
                    rc, lines = self.main(c, "--db", self.db, "--apply", "--append")              # the next one finishes it
                    self.assertEqual((rc, self.stored()), (0, 4), lines)

    def test_the_facts_are_counted_too_and_an_order_on_record_is_not(self):
        row = dict(BASE, stage=8, pr=5, tagged=True)
        e = Dies(4, RuntimeError("x"))
        self.machine(lambda: e)
        self.assertEqual(self.main(self.copy(row), "--db", self.db, "--apply")[1], ["REFUSED: the import stopped, NOT CHECKED: 3 events were stored (x)"])
        e.n, e.at = 0, 2                                                                         # the row is there: nothing but the last fact is new, then verify asks
        self.assertEqual((self.main(self.copy(row), "--db", self.db, "--apply", "--append")[1], self.stored()), (["REFUSED: the import stopped, NOT CHECKED: 1 events were stored (x)"], 4))

    def test_a_machine_that_is_not_there_is_exit_2(self):
        def none():
            raise FileNotFoundError(2, "No such file or directory", "node")
        self.machine(none)
        for apply in ((), ("--apply",)):
            rc, lines = self.main(self.copy(BASE), "--db", self.db, *apply)
            self.assertEqual((rc, len(lines), lines[0].startswith("REFUSED: the import stopped, NOT CHECKED: 0 events were stored (")), (2, 1, True), lines)

    def test_a_replay_that_no_longer_folds_is_a_mismatch_of_that_ticket_exit_1(self):
        """R2 (ALAN 25-11 12:47, FINAL; until then the whole rebuild raised: exit 2): that ticket is named with its seq, nothing is said equal, the other row is rebuilt as it was."""
        c = self.copy(BASE)
        self.machine(lambda: XE)
        self.assertEqual(self.main(c, "--db", self.db, "--apply")[0], 0)
        with contextlib.closing(db.connect(self.db)) as con:
            seq = con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets) VALUES ('10', ?, 'Head', 'x', 5, '{}')", (json.dumps({"kind": "NO_SUCH_KIND"}),)).lastrowid
            was = [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]
        text = f"the row is frozen and its log no longer folds (seq {seq}): unknown event 'NO_SUCH_KIND'"
        for apply in ((), ("--apply",)):
            rc, lines = self.main(c, "--db", self.db, "--append", *apply)
            self.assertEqual((rc, lines[1], [x for x in lines if "MISMATCH" in x]), (1, "replay equals the table: False; mismatches against the source: 1", ["  MISMATCH row 10 log: old 'every event folds', new \"" + text + '"']), lines)  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError
            with contextlib.closing(db.connect(self.db)) as con:
                now = [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]
                listed = {x["ticket"]: [m for m in x["rule_changed"] if m.get("what") == "frozen"] for x in readapi.rule_changed(con)}
            self.assertEqual([r for r in now if r["ticket"] == "9"], [r for r in was if r["ticket"] == "9"])          # the other ticket: rebuilt, as it was
            self.assertEqual(listed, {} if not apply else {"10": [{"what": "frozen", "seq": seq, "reason": "unknown event 'NO_SUCH_KIND'", "text": text}]})  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError

    def cannot(self, f, *more):
        """The dry run and --apply say the same, exit 2, and nothing is made."""
        c, was = self.copy(BASE, dict(BASE, row=10)), self.there()
        dry, done = self.main(c, "--db", f, *more), self.main(c, "--db", f, "--apply", *more)
        self.assertEqual((dry, dry[0], len(dry[1]), dry[1][0].startswith("REFUSED: the database could not be opened, NOT CHECKED (")), (done, 2, 1, True), (dry, done))
        self.assertEqual(self.there(), was)

    @unittest.skipIf(os.geteuid() == 0, "root writes everywhere")
    def test_a_file_that_cannot_be_written_is_exit_2_in_both(self):
        """F3."""
        self.copy(BASE)
        self.cannot(str(self.dir / "no" / "x.db"))
        self.cannot(str(self.dir / "c.json" / "x.db"))
        os.chmod(self.file("run", "x"), 0o755)
        self.cannot(str(self.dir / "run" / "x.db"))
        self.machine(lambda: XE)
        self.assertEqual(self.main(self.copy(BASE), "--db", self.db, "--apply")[0], 0)
        os.symlink(self.db, self.dir / "link.db")
        os.chmod(self.db, 0o444)
        for f in (self.db, str(self.dir / "link.db")):
            self.cannot(f, "--append")
            self.cannot(f)
        os.chmod(self.db, 0o644)
        for mode in (0o555, 0o666):
            sub = self.dir / ("d%o" % mode)
            sub.mkdir()
            shutil.copy(self.db, sub / "n.db")
            os.symlink(sub / "n.db", self.dir / ("link%o.db" % mode))
            os.chmod(sub, mode)
            self.addCleanup(os.chmod, sub, 0o755)
            for f in (sub / "n.db", self.dir / ("link%o.db" % mode), sub / "new.db"):
                self.cannot(str(f), "--append")
        self.assertEqual(self.main(self.copy(BASE), "--db", self.db, "--append")[0], 0)

    @unittest.skipIf(os.geteuid() == 0, "root writes everywhere")
    def test_a_write_that_fails_and_could_not_be_seen_is_exit_2(self):
        self.machine(lambda: XE)
        self.assertEqual(self.main(self.copy(BASE), "--db", self.db, "--apply")[0], 0)
        os.chmod(self.db, 0o444)
        with mock.patch("os.access", lambda *a: True):
            rc, lines = self.main(self.copy(dict(BASE, row=10)), "--db", self.db, "--append", "--apply")
        self.assertEqual((rc, len(lines), lines[0].startswith("REFUSED: the import stopped, NOT CHECKED: 0 events were stored (")), (2, 1, True), lines)

    def test_an_apply_that_is_refused_does_not_migrate(self):
        """O3."""
        three_migrations(self.db)
        with contextlib.closing(db.connect(self.db)) as con:
            con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets) VALUES ('1', '{\"kind\":\"CREATED\"}', 'Head', 'o', 1, '{}')")
        was = sha(self.db)
        for apply in ((), ("--apply",)):
            rc, lines = self.main(self.copy(BASE), "--db", self.db, *apply)
            self.assertEqual((rc, lines), (1, ["REFUSED: the database already holds events: give append=True (--append) to add to it"]))
            self.assertEqual((sha(self.db), self.there()), (was, ["c.json", "n.db"]))

    def test_an_event_that_came_in_since_the_look_is_still_refused(self):
        self.machine(lambda: XE)
        real = db.migrate

        def late(con):
            real(con)
            con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets) VALUES ('1', '{\"kind\":\"CREATED\"}', 'Head', 'o', 1, '{}')")
        with mock.patch.object(importer.db, "migrate", late):
            rc, lines = self.main(self.copy(BASE), "--db", self.db, "--apply")
        self.assertEqual((rc, lines[0][:46]), (1, "REFUSED: the database already holds events: gi"))

    def test_a_journal_of_a_killed_writer(self):
        """F2: the dry run does not write, so it cannot take the journal back: NOT CHECKED, and the first page says so. --apply takes it back and goes on."""
        c = self.copy(BASE)
        self.machine(lambda: XE)
        self.assertEqual(self.main(c, "--db", self.db, "--apply")[0], 0)
        subprocess.run([sys.executable, "-c", """
import os, sqlite3
k = sqlite3.connect('n.db', isolation_level=None)
k.execute('PRAGMA cache_size=1'); k.execute('PRAGMA cache_spill=1'); k.execute('BEGIN IMMEDIATE')
for i in range(400): k.execute("INSERT INTO rejected (ts,reason,payload) VALUES (1,?,'{}')", ('x' * 3000,))
os._exit(9)"""], cwd=self.dir, timeout=30)
        self.assertIn("n.db-journal", self.there())
        was = sha(self.db)
        rc, lines = self.main(c, "--db", self.db, "--append")
        self.assertEqual((rc, lines[0].startswith("REFUSED: the database could not be opened, NOT CHECKED ("), sha(self.db)), (2, True, was), lines)
        self.assertEqual(self.main(c, "--db", self.db, "--append", "--apply")[0], 0)
        with contextlib.closing(db.connect(self.db)) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0)
        self.assertIn("journal", importer.__doc__)
        self.assertNotIn("and says what --apply would say.", importer.__doc__)

    def test_a_rejected_row_is_exit_1(self):
        imported_one = ["replay equals the table: True; mismatches against the source: 1", "  MISMATCH row 9 title: old 'other', new 't'"]      # 7.2: title is compared; verify reads the LAST row of a number, the import took the first
        skipped_both = ["replay equals the table: True; mismatches against the source: 0"]                                                    # nothing imported, nothing compared
        for rows, want in (((BASE, dict(BASE, title="other")), imported_one), ((dict(BASE, release="none"), dict(BASE, release="none", title="other")), skipped_both)):
            rc, lines = self.main(self.copy(*rows), "--db", self.db)
            self.assertEqual((rc, "1 rejected" in lines[0], [x for x in lines if x.startswith("replay equals the table: ") or "MISMATCH" in x]), (1, True, want), lines)  # moved with N2/7.2 = A (Wanda 26-11 06:22): was (rc, "1 rejected" in lines[0], any("mismatches against the source: 0" in x for x in lines)) == (1, True, True)
        self.assertEqual(self.main(self.copy(BASE), "--db", self.db)[0], 0)
        self.assertEqual(self.main(self.copy(BASE, dict(BASE, row=10, release="none")), "--db", self.db)[0], 0, "a skipped row is not a rejected one")

    def test_a_list_that_is_cut_says_so(self):
        def lines(n, row, head):
            got = self.main(self.copy(*(dict(row, row=100 + i) for i in range(n))), "--db", self.db)[1]
            return [x for x in got if x.startswith(head)], [x for x in got if x.startswith("  ... and ")]
        pin, none, nopr = dict(BASE, pin="yes"), dict(BASE, release="none"), dict(BASE, stage=7, pr="")
        for row, head, top, word in ((pin, "  MISMATCH row ", 50, "MISMATCH"), (none, "  SKIPPED row ", 40, "SKIPPED"), (nopr, "  row ", 40, "without full evidence")):
            with self.subTest(word=word):
                got, more = lines(top, row, head)
                self.assertEqual((len(got), more), (top, []))
                got, more = lines(top + 3, row, head)
                self.assertEqual((len(got), more), (top, ["  ... and 3 more %s, not shown" % word]))


class ReadApi(Tmp):
    def setUp(self):
        super().setUp()
        self.f = str(self.dir / "l.db")
        ticket(db.migrate(db.connect(self.f)))
        self.serve(self.f)

    def serve(self, f):
        srv = readapi.make_server(f)
        srv.handle_error = lambda *a: None
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.port = srv.server_address[1]

    def ask(self, method, path="/api/health"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        with contextlib.closing(c):
            c.request(method, path)
            r = c.getresponse()
            return r.status, r.read(), r.getheader("Content-Type")

    def test_any_other_method_is_405(self):
        for m in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "PROPFIND", "get", "FOO"):
            with self.subTest(method=m):
                st, body, kind = self.ask(m)
                self.assertEqual((st, kind), (405, "application/json"), body)
                self.assertEqual(json.loads(body), {"ok": False, "error": "read only: GET is the only method"})
        self.assertEqual(self.ask("GET")[0], 200)

    def test_a_head_is_405_and_has_no_body(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall(b"HEAD /api/health HTTP/1.0\r\n\r\n")
            got = b""
            while chunk := s.recv(4096):
                got += chunk
        head, _, body = got.partition(b"\r\n\r\n")
        self.assertEqual((head.split(b" ")[1], body), (b"405", b""), got)
        self.assertIn(b"Cache-Control: no-store", head)

    def test_the_handler_is_otherwise_what_it_was(self):
        srv = readapi.make_server(self.f)
        self.addCleanup(srv.server_close)
        h = srv.RequestHandlerClass.__new__(srv.RequestHandlerClass)
        self.assertFalse(hasattr(h, "no_such_thing"))
        self.assertTrue(hasattr(h, "do_ANYTHING"))

    def test_a_number_is_plain_digits(self):
        con = readapi.open_readonly(self.f)
        for n in ("٣", "١٠", "²", "1_0", "+1", " 1", "1 ", "1\n", "1.0", "", "--1", "0x1"):
            for q in ("/api/tickets?limit=", "/api/tickets?limit=5&offset=", "/api/rejected?limit=", "/api/history/1500?since=", "/api/tickets?stage="):
                got = readapi.route(con, q + quote(n))
                if n == "":                                                                     # an empty value is named (O5)
                    self.assertEqual((got[0], "is empty" in got[1]["error"]), (400, True), (q, n))
                else:
                    self.assertEqual(got, (400, {"ok": False, "error": "bad request"}), (q, n))
        for q, n in (("/api/tickets?limit=1", 200), ("/api/tickets?limit=007&offset=0", 200), ("/api/tickets?limit=0", 400), ("/api/tickets?offset=-1", 400), ("/api/history/1500?since=0", 200),
                     ("/api/history/1500?since=" + str(2 ** 63 - 1), 200), ("/api/history/1500?since=" + str(2 ** 63), 400), ("/api/tickets?limit=" + "9" * 30, 200), ("/api/tickets?limit=" + "9" * 5000, 400),
                     ("/api/tickets?stage=0", 200), ("/api/tickets?stage=8", 400), ("/api/tickets?stage=-1", 400)):
            self.assertEqual(readapi.route(con, q)[0], n, q[:60])
        self.assertEqual((readapi.tickets(con, stage=0, limit=1)["total"], readapi.tickets(con, stage="1")["total"]), (1, 0))
        self.assertEqual(readapi.route(con, "/api/tickets?stage=0")[1]["total"], 1)

    def test_a_name_with_odd_letters_is_the_file_itself(self):
        """O4."""
        for name in ("a?b.db", "c#d.db", "e%20f.db", "g h.db"):
            f = self.dir / name
            shutil.copy(self.f, f)
            was = sorted(p.name for p in self.dir.iterdir())
            con = readapi.open_readonly(str(f))
            self.addCleanup(con.close)
            try:
                got = readapi.route(con, "/api/health")
            except sqlite3.Error as e:
                got = e
            self.assertEqual(sorted(p.name for p in self.dir.iterdir()), was)
            self.assertEqual(got, (200, {"ok": True, "tickets": 1, "events": 1, "rejected": 0, "last_seq": 1}))
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM events")
        with self.assertRaises(sqlite3.OperationalError):
            readapi.open_readonly(str(self.dir / "none?.db")).execute("SELECT 1 FROM events")
        self.assertFalse((self.dir / "none").exists() or (self.dir / "none?.db").exists())
        os.chdir(self.dir)
        self.addCleanup(os.chdir, str(ROOT))
        readapi.open_readonly("l.db").close()

    def test_a_filter_that_is_not_one_is_400_with_its_name(self):
        """O5."""
        con = readapi.open_readonly(self.f)
        self.addCleanup(con.close)
        no = lambda q, what: self.assertEqual(readapi.route(con, q), (400, {"ok": False, "error": what}), q)
        known = {"tickets": ("stage", "owner", "release", "blocked", "limit", "offset"), "history/1500": ("since",), "rejected": ("ticket", "limit")}
        for r in ("health", "ticket/1500", "tickets", "history/1500", "rejected", "stuck", "pinned", "held", "alarms", "escalations", "rule_changed", "gates", "partial", "sweep_paused", "no_progress"):
            self.assertEqual(readapi.route(con, "/api/" + r)[0], 200, r)
            for k in ("stages", "Stage", "stage ", "", "x" * 300, "since", "ticket", "limit", "offset", "stage", "owner", "release", "blocked"):
                if k not in known.get(r, ()):
                    no("/api/%s?%s=1" % (r, quote(k)), "filter '%s' is not known here" % k[:60])
            for k in known.get(r, ()):
                self.assertEqual(readapi.route(con, "/api/%s?%s=1" % (r, k))[0], 200, (r, k))
                for q in ("%s=1&%s=1", "%s=1&%s=", "%s=&%s=1"):
                    no("/api/%s?%s" % (r, q % (k, k)), "filter '%s' is given twice" % k)
                for q in ("%s=", "%s"):
                    no("/api/%s?%s" % (r, q % k), "filter '%s' is empty" % k)
        self.assertEqual(readapi.route(con, "/api/tickets?stage=0&owner=cap&release=1&blocked=x&limit=1&offset=0")[0], 200)
        self.assertEqual(readapi.route(con, "/api/tickets?limit=5&limits=5")[1]["error"], "filter 'limits' is not known here")
        self.assertEqual(readapi.route(con, "/api/nothing?x=1")[0], 404)
        self.assertEqual(readapi.route(con, "/api/ticket/nope?")[0], 404)

    def test_a_stage_that_does_not_exist_is_400(self):
        con = readapi.open_readonly(self.f)
        self.addCleanup(con.close)
        for n in range(8):
            self.assertEqual(readapi.route(con, "/api/tickets?stage=%d" % n)[0], 200)
        for n in ("8", "9", "-1", "99"):
            self.assertEqual(readapi.route(con, "/api/tickets?stage=" + n), (400, {"ok": False, "error": "bad request"}), n)

    def test_a_limit_that_is_cut_is_said(self):
        con = readapi.open_readonly(self.f)
        self.addCleanup(con.close)
        for r in ("rejected", "tickets"):
            self.assertEqual([readapi.route(con, "/api/%s%s" % (r, q))[1].get("limit") for q in ("", "?limit=7", "?limit=500", "?limit=501")], [100, 7, 500, 500], r)
        self.assertEqual(readapi.route(con, "/api/rejected")[1]["rejected"], [])

    def test_a_wrong_command_line_is_refused(self):
        """O6."""
        for argv, why in ((("--db",), "--db needs a value"), (("--port",), "--port needs a value"), (("--db", "--port", "1"), "--db needs a value"), (("--db", ""), "--db needs a value"), (("--port", "--db"), "--port needs a value"),
                          (("--port", "x"), "--port 'x' is no port"), (("--port", "-1"), "--port '-1' is no port"), (("--port", "1_0"), "--port '1_0' is no port"), (("--port", "٣"), "--port '٣' is no port"), (("--port", "65536"), "--port '65536' is no port"),
                          (("--prot", "1"), "unknown argument --prot"), (("x",), "unknown argument x"), (("--db=" + self.f,), "unknown argument --db="), (("--db", self.f, self.f), "unknown argument " + self.f)):
            with self.subTest(argv=argv):
                lines = []
                with mock.patch.object(readapi, "make_server", side_effect=AssertionError("it served")):
                    rc = self.said(lines, *argv)
                self.assertEqual((rc, len(lines), lines[0].startswith("REFUSED: " + why)), (1, 1, True), lines)
        got = end(start("bifrost.readapi", "--prot", "1", cwd=self.dir), 20)
        self.assertEqual(got, (1, "REFUSED: unknown argument --prot", "REFUSED: unknown argument --prot\n"))

    def said(self, lines, *argv):
        try:
            return readapi.main(list(argv), out=lines.append)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a traceback, not an answer: {e!r}")

    def test_a_right_one_serves_what_it_names(self):
        class Srv:
            server_address = ("127.0.0.1", 5)

            def serve_forever(self):
                asked.append("served")
        for argv, want in (((), ["bifrost.db", 8780]), (("--db", "x"), ["x", 8780]), (("--port", "0", "--db", "x"), ["x", 0]), (("--port", "65535"), ["bifrost.db", 65535])):
            asked, lines = [], []
            with mock.patch.object(readapi, "make_server", lambda *a: asked.extend(a) or Srv()):
                self.assertEqual(self.said(lines, *argv), 0)
            self.assertEqual((asked, lines), (want + ["served"], ["read API on http://127.0.0.1:5/api/health (database %s, read only)" % want[0]]))

    def old(self, con):
        for p in ("tickets", "tickets?stage=3", "stuck", "partial", "rule_changed", "gates", "ticket/575"):
            with self.subTest(path=p):
                try:
                    st, body = readapi.route(con, "/api/" + p)
                except Exception as e:  # noqa: BLE001
                    self.fail(f"an error, not an answer: {e!r}")
                self.assertEqual((st, body["ok"]), (503, False))
                self.assertRegex(body["error"], r"^row \d+ is stored at stage 8, which is no stage: the file was saved under another numbering, NOT CHECKED$")

    @unittest.skipUnless(OLD_FILE.exists(), "the import of 24-11 is not on this box")
    def test_the_import_of_24_11_is_answered_with_the_reason(self):
        was = hashlib.sha256(OLD_FILE.read_bytes()).hexdigest()
        con = readapi.open_readonly(OLD_FILE)
        self.old(con)
        for p in ("health", "history/575", "rejected", "held", "pinned", "alarms", "escalations"):
            self.assertEqual(readapi.route(con, "/api/" + p)[0], 200, p)
        self.assertEqual(readapi.route(con, "/api/ticket/99999")[0], 404)
        con.close()
        self.serve(str(OLD_FILE))
        st, body, _ = self.ask("GET", "/api/tickets")
        self.assertEqual((st, "is stored at stage 8" in json.loads(body)["error"]), (503, True))
        self.assertEqual(hashlib.sha256(OLD_FILE.read_bytes()).hexdigest(), was)

    def test_so_is_a_small_file_with_a_row_at_8_and_it_reads_again_after_a_rebuild(self):
        con = ticket(db.connect(self.f), "575")
        con.execute("DROP TRIGGER tickets_stage_update")
        con.execute("UPDATE tickets SET stage = 8 WHERE ticket = '575'")
        self.old(con)
        self.assertEqual(readapi.route(con, "/api/ticket/1500")[0], 200)
        ledger.rebuild(con, XE)
        self.assertEqual([readapi.route(con, "/api/" + p)[0] for p in ("tickets", "gates", "ticket/575")], [200] * 3)


if __name__ == "__main__":
    unittest.main()
