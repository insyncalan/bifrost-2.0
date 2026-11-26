"""25-11, gaps of the mutation runs (group "names"): who is the same person. Asked through every door that rests on it: the author stamps and reads nothing of their own (REVIEW_APPROVE, READ_APPROVE), a builder of the change, also one who was replaced, and a fixer do not
read it (READ_APPROVE, READ.json:132), and a read that stands carries no merge when it is of one of them (MERGED). The one who is said to have done it may be told with a mark before or after the name, among other words, with a mail or a long name in brackets; what a
READER has in brackets is not the reader's name. What is asked of forms of a name is asked at the door only: an old log folds; the same name exactly was always refused, there too. A row stored by older code has no list of builders."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
BY_NAME = ("stamp", "author", "builder", "fixer", "merge")

# (said, the one who reads or stamps): the same person
SAME = (
    ("-reader-1", "reader-1"), ("_reader-1", "reader-1"), (".reader-1", "reader-1"),                                  # each mark before the name, and more than one
    ("__reader-1", "reader-1"), ("--reader-1", "reader-1"), ("..reader-1", "reader-1"), ("._-reader-1", "reader-1"),
    ("reader-1_", "reader-1"), ("reader-1-", "reader-1"), ("reader-1.", "reader-1"),                                  # and after it
    ("reader-1__", "reader-1"), ("reader-1...", "reader-1"), ("__reader-1__", "reader-1"), ("x, reader-1_-.", "Reader-1"),
    ("reader-1", "__reader-1__"), ("x and reader-1", "-reader-1"),
    ("@Мария", "Мария"), ("x, МАРИЯ", "мария"), ("@李", "李"), ("@Иван-2", "иван-2"),                                 # letters that are not a to z
    ("reader-1, x", "Reader-1 (Anna) <a@b.c>"), ("x; reader-1; y", "<a@b.c> reader-1 (Anna) (team 7)"),               # every bracket of the reader is taken away
    ("Anna B, x", "Anna(team 7)B"), ("x, Anna B", "Anna <a@b.c>B"),                                                   # a bracket stands between two words
    ("reader-1, x", "(Anna) reader-1 (team 7)"), ("reader-1, x", "<a@b.c> reader-1 <d@e.f>"),                         # a bracket ends at its own end
    ("Anna (reader-1)", "reader-1"), ("Anna <reader-1>", "@Reader-1"), ("Anna (Berg)", "anna berg"),                  # the one who is SAID, with brackets: all of it is said
    ("(Anna)", "(ANNA)"), ("<anna@b.c>", " <Anna@b.c> "),                                       # no word outside the brackets: the same text is the same name
)
# another person
OTHER = (("anna_b", "anna"), ("anna_b", "b"), ("x, anna_b", "Anna"), ("@José", "jos"), ("Мария-2", "мария"),
         ("reader-1", "r9 (for reader-1)"), ("reader-1", "r9 <reader-1@b.c>"), ("reader-1", "reader-11 (Anna) <reader-1>"),
         ("...", "r9"), ("@@", "r9"), ("(Anna)", "(Berg)"))


def row(author, step):
    t = XT.__new__(XT)
    t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
    t.do("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": author})
    return t.reach(step)


def read(actor):
    return {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)}


def build(t, *names):
    for n in names:
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": n, "points_hash": "v1"})


def ask(door, said, actor):
    """The reason the door refuses `actor` with, or None: `said` is the author, a builder before this one, the fixer."""
    if door == "stamp":
        return row(said, 0).refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": actor, "lint_ok": True})
    if door == "author":
        return row(said, 4).refused("FDE", read(actor))
    t = XT(4)
    if door == "builder":
        build(t, said, "fde-7")
        return t.refused("FDE", read(actor))
    if door == "fixer":
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": said})
        return t.refused("FDE", read(actor))
    t.do("FDE", read(actor))                                                                          # merge: the read stands before the builder comes and goes
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    build(t, said, "fde-7")
    return t.refused("Head", dict(MERGE))


class Doors(unittest.TestCase):
    def test_the_same_person_in_every_form_at_every_door(self):
        for said, actor in SAME:
            for door in BY_NAME:
                self.assertIsNotNone(ask(door, said, actor), (door, said, actor))

    def test_another_person_at_every_door(self):
        for said, actor in OTHER:
            for door in BY_NAME:
                self.assertIsNone(ask(door, said, actor), (door, said, actor))

    def test_one_with_no_letter_or_digit_stamps_and_reads_nothing(self):      # R11 (ALAN 25-11 12:47): ("@@", "@@") stood in SAME, ("reader-1", "@@") in OTHER
        for said in ("reader-1", "@@"):
            for door in ("stamp", "author", "builder", "fixer"):
                r = ask(door, said, "@@")                                                             # (the author or the builder under their own very name: refused before, READ.json:132)
                self.assertTrue("no letter or digit" in (r or "") or (said == "@@" and "different reader must read" in (r or "")), (door, said, r))
            with self.assertRaisesRegex(Rejected, "no letter or digit"):                              # merge: no such read is given
                ask("merge", said, "@@")

    def test_a_builder_who_came_and_went_under_a_read_carries_no_merge(self):
        for said in ("@reader-1", "x, reader-1", "Anna (reader-1)"):
            self.assertIn("different reader", ask("merge", said, "reader-1") or "", said)

    def test_a_row_with_no_author_is_stamped_and_read(self):
        self.assertIsNone(ask("stamp", None, "r9"))
        self.assertIsNone(ask("author", None, "r9"))

    def test_a_row_stored_by_older_code_without_a_list_of_builders_is_read(self):
        for actor, ok in (("r9", True), ("fde-9", False), ("pm-1", False)):
            t = XT(4)
            t._st["context"]["pr"].pop("builders")
            self.assertEqual(t.refused("FDE", read(actor)) is None, ok, actor)
        t = XT(6)
        t._st["context"]["pr"].pop("builders")
        self.assertIsNone(t.refused("Head", dict(MERGE)))


class OldLog(unittest.TestCase):
    """What a log of older code holds folds (ledger.rebuild); what was always refused stops that ticket (R2, ALAN 25-11 12:47; until then the rebuild; tests/test_fold_old_log_25_11.py: the checks of the evidence are not relaxed)."""

    def rebuilt(self, step, ev, *before):
        t = L(step)
        for by, e in before:
            self.assertIsNone(t.do(by, e))
        self.assertIsNotNone(t.do("FDE", dict(ev)), ev)                                               # at the door of today: refused
        r = t.con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", ("T", json.dumps(ev), "FDE", "old", t.ts + 60, r["rulesets"], r["to_state"], r["to_state"]))
        was = rows(t.con)[0]
        ledger.rebuild(t.con, XE)
        if ledger.load_state(t.con, "T")["status"] == "error":                                        # moved with R2 (ALAN 12:47 FINAL): was RuntimeError
            self.assertIn("no longer folds", stopped(self, t.con, was)["text"])
            return None
        return t.s

    def stamp(self, actor):
        s = self.rebuilt(0, {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": actor, "lint_ok": True})
        return s and s["lint"]["review_actor"]

    def reads(self, actor, *before):
        s = self.rebuilt(4, read(actor), *before)
        return s and s["read"]["actor"]

    def test_another_form_of_a_name_folds(self):
        for actor in ("@pm-1", "pm-1 <a@b.c>", "pm-1."):
            self.assertEqual(self.stamp(actor), actor)
            self.assertEqual(self.reads(actor), actor)

    def test_the_name_itself_never_did(self):
        self.assertIsNone(self.stamp("pm-1"))
        self.assertIsNone(self.reads("pm-1"))
        for actor in ("reader-1", " READER-1 ", "Reader-1"):
            self.assertIsNone(self.reads(actor, ("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": "reader-1"})), actor)
        self.assertEqual(self.reads("@reader-1", ("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9, "fixed_by": "reader-1"})), "@reader-1")


if __name__ == "__main__":
    unittest.main()
