"""P11 cutover: the ledger reducer `dume.fold` knows the EPIC_SPLIT event (the Dum-E op `ledger.epic_split`): the epic row's state holds epic_split = {title, parts[, by]}.
Event: {kind: EPIC_SPLIT, title: 'Epic - N Features <description>', parts: [N sub-ticket numbers], by?}; the ticket is the epic row. A malformed one writes no key (the unknown-kind path).
Temp ledgers only. Run: cd engine && python3 -m unittest tests.test_p11_fold_epic_split"""
import contextlib
import copy
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
from bifrost import dume, ledger_check, seed  # noqa: E402
from release import cut_ready  # noqa: E402
from test_p1_ledger_gateway import env, T0  # noqa: E402

EPIC = "1726"
TITLE = "Epic - 3 Features split a big ticket"
PARTS = [1727, 1728, 1729]


def split(title=TITLE, parts=None, ticket=EPIC, seq=2, **kw):
    ev = {"kind": "EPIC_SPLIT", "title": title, "parts": list(PARTS) if parts is None else parts}
    ev.update(kw)
    return env(ticket=ticket, seq=seq, event=ev, ts=T0 + seq, stage=None, sid=f"{ticket}-{seq}")


def created(ticket=EPIC):
    return env(ticket=ticket, seq=1, kind="TICKET_CREATED", stage=0, ts=T0 + 1)


def replay(events):
    st = None
    for e in events:
        st = dume.fold(st, e)
    return st


def state_of(path, ticket):
    con = sqlite3.connect(path)
    try:
        return json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket=?", (ticket,)).fetchone()[0])
    finally:
        con.close()


class Fold(unittest.TestCase):
    def test_a_replay_with_an_epic_split_gives_the_epic_state_with_title_and_parts(self):
        st = replay([created(), split()])
        self.assertEqual(st["epic_split"], {"title": TITLE, "parts": PARTS})
        self.assertEqual((st["stage"], st["work_state"]), (0, "active"))

    def test_by_is_kept_only_when_the_event_carries_it(self):
        self.assertEqual(replay([created(), split(by="owner-a")])["epic_split"], {"title": TITLE, "parts": PARTS, "by": "owner-a"})
        self.assertNotIn("by", replay([created(), split()])["epic_split"])

    def test_the_parts_in_the_state_are_a_copy_not_the_events_own_list(self):
        e = split()
        st = replay([created(), e])
        e["event"]["parts"].append(9999)
        self.assertEqual(st["epic_split"]["parts"], PARTS)

    def test_an_epic_split_as_the_first_event_of_a_row_also_gives_the_key(self):
        self.assertEqual(replay([split(seq=1)])["epic_split"], {"title": TITLE, "parts": PARTS})

    def test_a_replay_twice_is_equal_and_the_input_state_is_not_mutated(self):
        log = [created(), split()]
        self.assertEqual(replay(log), replay(log))
        before = replay([created()])
        snap = copy.deepcopy(before)
        after = dume.fold(before, split())
        self.assertEqual(before, snap)
        self.assertNotIn("epic_split", before)
        self.assertIn("epic_split", after)
        self.assertIsNot(after, before)

    def test_the_event_is_not_mutated(self):
        e = split(by="owner-a")
        snap = copy.deepcopy(e)
        replay([created(), e])
        self.assertEqual(e, snap)

    def test_a_second_identical_split_gives_the_same_state(self):
        once = replay([created(), split()])
        twice = replay([created(), split(), split(seq=3)])
        self.assertEqual({k: v for k, v in twice.items()}, once)

    def test_a_different_second_split_replaces_the_first(self):
        """P8-17: the last EPIC_SPLIT event of an epic is its whole list; the state holds the same split the reader takes."""
        for other in (split(title="Epic - 2 Features other", parts=[1801, 1802], seq=3),
                      split(parts=[1727, 1728, 1730], seq=3),
                      split(title="Epic - 3 Features changed words", seq=3)):
            self.assertEqual(replay([created(), split(), other])["epic_split"], replay([created(), other])["epic_split"])
            self.assertNotEqual(replay([created(), split(), other])["epic_split"], replay([created(), split()])["epic_split"])

    def test_a_malformed_second_split_keeps_the_first(self):
        self.assertEqual(replay([created(), split(), split(title="no form", seq=3)]), replay([created(), split()]))

    def test_a_malformed_first_split_then_a_good_one_gives_the_good_one(self):
        bad = split(title="no form", seq=2)
        self.assertEqual(replay([created(), bad, split(seq=3)])["epic_split"], {"title": TITLE, "parts": PARTS})

    def test_malformed_variants_leave_no_epic_split_key(self):
        long_title = "Epic - 3 Features " + "x" * 300
        cases = {
            "title without the form": dict(title="Split a ticket"),
            "title Epic - 3 Features with no description": dict(title="Epic - 3 Features"),
            "title with N zero": dict(title="Epic - 0 Features x", parts=[]),
            "title with N leading zero": dict(title="Epic - 03 Features x"),
            "title with a double space": dict(title="Epic -  3 Features x"),
            "title with a trailing space": dict(title=TITLE + " "),
            "title with a leading space": dict(title=" " + TITLE),
            "title with a trailing newline": dict(title=TITLE + "\n"),
            "title with a tab": dict(title="Epic - 3 Features a\tb"),
            "title over 256 characters": dict(title=long_title),
            "title not text": dict(title=7),
            "title missing": dict(title=None),
            "N more than the parts": dict(title="Epic - 4 Features x"),
            "N fewer than the parts": dict(title="Epic - 2 Features x"),
            "one part": dict(title="Epic - 1 Features x", parts=[1727]),
            "no parts": dict(title="Epic - 2 Features x", parts=[]),
            "duplicate part": dict(parts=[1727, 1727, 1728]),
            "the epic in the parts": dict(parts=[1726, 1727, 1728]),
            "parts not a list": dict(parts="1727,1728,1729"),
            "parts a tuple-like dict": dict(parts={"a": 1}),
            "parts missing": dict(parts=None),
            "a bool among the parts": dict(parts=[1727, True, 1729]),
            "a str among the parts": dict(parts=[1727, "1728", 1729]),
            "a float among the parts": dict(parts=[1727, 1728.0, 1729]),
            "a zero part": dict(parts=[0, 1728, 1729]),
            "a negative part": dict(parts=[-1, 1728, 1729]),
        }
        for name, kw in cases.items():
            ev = {"kind": "EPIC_SPLIT", "title": TITLE, "parts": list(PARTS)}
            ev.update(kw)
            if kw.get("parts") is None and "parts" in kw:
                del ev["parts"]
            if kw.get("title") is None and "title" in kw:
                del ev["title"]
            e = env(ticket=EPIC, seq=2, event=ev, ts=T0 + 2, stage=None)
            self.assertNotIn("epic_split", replay([created(), e]), name)
            self.assertFalse(dume.epic_split_ok(e), name)

    def test_epic_split_ok_compares_the_ticket_and_the_parts_as_whole_numbers(self):
        """A ticket written with a leading zero ('007') is the epic row 7: a part 7 is the epic itself, whichever way the number is written."""
        self.assertFalse(dume.epic_split_ok(split(title="Epic - 2 Features x", parts=[7, 8], ticket="007")))
        self.assertFalse(dume.epic_split_ok(split(title="Epic - 2 Features x", parts=[7, 8], ticket="7")))
        self.assertTrue(dume.epic_split_ok(split(title="Epic - 2 Features x", parts=[8, 9], ticket="007")))
        self.assertNotIn("epic_split", replay([created("007"), split(title="Epic - 2 Features x", parts=[7, 8], ticket="007")]))

    def test_a_non_numeric_ticket_is_not_an_epic_row_for_the_parts_check(self):
        e = split(ticket="abc", parts=[1, 2, 3])
        self.assertEqual(replay([created("abc"), e])["epic_split"]["parts"], [1, 2, 3])
        self.assertTrue(dume.epic_split_ok(e))

    def test_two_parts_is_the_smallest_whole_split(self):
        e = split(title="Epic - 2 Features two parts", parts=[1801, 1802])
        self.assertEqual(replay([created(), e])["epic_split"], {"title": "Epic - 2 Features two parts", "parts": [1801, 1802]})
        self.assertTrue(dume.epic_split_ok(e))

    def test_the_helper_accepts_the_good_one_and_a_title_of_exactly_256(self):
        self.assertTrue(dume.epic_split_ok(split()))
        t = "Epic - 3 Features " + "x" * (256 - len("Epic - 3 Features "))
        self.assertEqual(len(t), 256)
        self.assertTrue(dume.epic_split_ok(split(title=t)))
        self.assertFalse(dume.epic_split_ok(split(title=t + "x")))

    def test_the_stage_head_and_since_rules_still_apply_to_the_split_event(self):
        e = env(ticket=EPIC, seq=2, event=split()["event"], ts=T0 + 9, stage=2, head="a" * 40)
        st = replay([created(), e])
        self.assertEqual((st["stage"], st["since"], st["head"]), (2, T0 + 9, "a" * 40))
        self.assertIn("epic_split", st)

    def test_other_kinds_fold_as_before(self):
        base = {"stage": 0, "sub_state": None, "work_state": "active", "head": None, "since": T0, "hold": None, "escalated_to": None}
        table = [
            (env(kind="NOTE", ts=T0, stage=0), base),
            (env(kind="HOLD_SET", ts=T0, stage=0, event={"kind": "HOLD_SET", "actor": "a", "reason": "r"}),
             dict(base, work_state="hold", hold={"actor": "a", "reason": "r", "since": T0})),
            (env(kind="ESCALATED", ts=T0, stage=3, event={"kind": "ESCALATED", "to": "lead"}),
             dict(base, stage=3, work_state="escalated", escalated_to="lead")),
            (env(kind="EPIC_SPLITX", ts=T0, stage=0, event={"kind": "EPIC_SPLITX", "title": TITLE, "parts": PARTS}), base),
        ]
        for e, want in table:
            self.assertEqual(dume.fold(None, e), want, e["event"]["kind"])

    def test_an_epic_split_on_a_seeded_row_keeps_the_engine_key_right(self):
        ev = {"kind": "SEEDED_FROM_OLD_LEDGER", "release": "1.3", "title": "x", "owner": "o", "pr": 5}
        s = env(ticket=EPIC, seq=1, event=ev, source="oldledger", actor="old-ledger-seed", role="Dum-E", ts=T0 + 1, stage=4)
        st = replay([s, split()])
        self.assertEqual(st["engine"], {"state": "4", "work": "active", "done_check_failed": False})
        self.assertEqual(st["epic_split"]["parts"], PARTS)
        self.assertEqual(st["release"], "1.3")


class LedgerPaths(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p11fes-")
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "ledger.db")
        gw = dume.Gateway(self.db, now=lambda: T0 + 100, decide=seed.decide)
        ev = {"kind": "SEEDED_FROM_OLD_LEDGER", "release": "1.3", "title": "x", "owner": "o", "pr": 5}
        for e in (env(ticket=EPIC, seq=1, event=ev, source="oldledger", actor="old-ledger-seed", role="Dum-E", ts=T0 + 1, stage=2),
                  split(), split(seq=3), split(title="Epic - 2 Features other", parts=[1801, 1802], seq=4),
                  env(ticket="2000", seq=1, kind="TICKET_CREATED", stage=0, ts=T0 + 1)):
            r = gw.append(e)
            self.assertEqual(r["status"], "accepted", r)
        gw.close()

    def test_the_live_write_equals_the_replay_for_an_epic_row(self):
        live = state_of(self.db, EPIC)
        self.assertEqual(live["epic_split"], {"title": "Epic - 2 Features other", "parts": [1801, 1802]})
        con = sqlite3.connect(self.db)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute("SELECT * FROM event_log WHERE ticket=? ORDER BY seq", (EPIC,)).fetchall()
            st = None
            for r in rows:
                st = seed.decide(st, dume._envelope(r))
        finally:
            con.close()
        self.assertEqual(st, live)

    def test_selfcheck_and_rebuild_give_no_differences_for_a_ledger_with_an_epic_split(self):
        r = ledger_check.selfcheck(self.db)
        self.assertEqual((r["code"], r["state_differences"]), (0, []), r)
        self.assertEqual(ledger_check.rebuild(self.db)["code"], 0)
        out = os.path.join(self.dir.name, "new.db")
        self.assertEqual(ledger_check.rebuild(self.db, out)["code"], 0)
        self.assertEqual(state_of(out, EPIC)["epic_split"], {"title": "Epic - 2 Features other", "parts": [1801, 1802]})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dume.main([self.db, "selfcheck"]), 0)

    def test_a_hand_edit_of_epic_split_in_the_state_is_found(self):
        import shutil
        p = os.path.join(self.dir.name, "edit.db")
        con = sqlite3.connect(self.db)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()
        shutil.copy(self.db, p)
        con = sqlite3.connect(p)
        con.execute("PRAGMA journal_mode = DELETE")
        st = state_of(p, EPIC)
        st["epic_split"]["parts"] = [1, 2, 3]
        con.execute("UPDATE ticket_state SET state=? WHERE ticket=?", (dume.canon(st), EPIC))
        con.commit()
        con.close()
        self.assertEqual(ledger_check.selfcheck(p)["code"], 1)


class FoldAndGate(unittest.TestCase):
    """P8-17: the fold keeps the last WHOLE split; the gate's reader (cut_ready.epics_from_ledger) takes the last event as it is. They differ for a malformed later split."""

    def ledger(self, *splits):
        d = tempfile.TemporaryDirectory(prefix="p11fg-")
        self.addCleanup(d.cleanup)
        db = os.path.join(d.name, "ledger.db")
        gw = dume.Gateway(db, now=lambda: T0 + 100, decide=seed.decide)
        for e in (created(),) + splits:
            self.assertEqual(gw.append(e)["status"], "accepted")
        gw.close()
        return db

    def test_a_malformed_later_split_fold_keeps_earlier_reader_takes_it(self):
        bad = split(title="no form", parts=[1801], seq=3)
        db = self.ledger(split(), bad)
        self.assertEqual(state_of(db, EPIC)["epic_split"], {"title": TITLE, "parts": PARTS})
        got = cut_ready.epics_from_ledger(db, [])
        self.assertEqual([(e["epic"], e["title"], [p["row"] for p in e["parts"]]) for e in got], [(EPIC, "no form", ["1801"])])

    def test_a_malformed_split_alone_fold_has_no_epic_split_reader_returns_it(self):
        db = self.ledger(split(title="no form", parts=[1801], seq=2))
        self.assertNotIn("epic_split", state_of(db, EPIC))
        got = cut_ready.epics_from_ledger(db, [])
        self.assertEqual([(e["epic"], e["title"], [p["row"] for p in e["parts"]]) for e in got], [(EPIC, "no form", ["1801"])])


if __name__ == "__main__":
    unittest.main()
