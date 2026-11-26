"""25-11 11:53, the Head (M20780; ALAN 11:43, DECISIONS item 61 option A): list 1. The closed state and the observed GitHub state, from firm rulings (25-11, M19185 and M19187): Q1 a reopened row passes a NEW tag check before it is shipped again; Q2 a delivered row closed on GitHub as
not_planned or duplicate is an alarm to the Head and never shipped; Q3 a look made before the REOPEN changes nothing, two opposite looks of one second are an alarm until a later look; and rollout plan :32
"a mismatch is an alarm": a Released row (7) not closed in the Ledger whose issue is seen open.
Chosen here, not ruled in words: (a) a "closed" look of the same second as the REOPEN is alarmed like a tie; (b) when the second of two opposite looks of one second says "open" after "closed", it counts as seen
open again (a new tag check); (c) a look that gives no reason, on an issue already seen closed, keeps the reason it was closed with; (d) a merged row (6, 7) is delivered work for Q2, its tag check passed or not.
LIMIT: an old log that has a PR_REVERTED or WRONG_TAG on a row which the earlier rules had closed and today's do not, may not fold: that ticket stops (M19687, R2)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, readapi  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

TIE = "open and closed on GitHub in one second: not known until a later look"
REOPENED = "closed on GitHub, reopened in the Ledger"
OPEN7 = "Released in the Ledger but open on GitHub"
NOT_DONE = ("not_planned", "duplicate", "NOT_PLANNED", "Duplicate", " not_planned ", "Not planned", "not-planned")


def seen(t, state, reason=None, **kw):
    t.do("CI", {"kind": "ISSUE_OBSERVED", "state": state, "reason": reason, "seen_ts": t.ts + 60, **kw})


def look(t, state, ts, reason=None):
    return t.refused("CI", {"kind": "ISSUE_OBSERVED", "state": state, "reason": reason, "seen_ts": ts})


def tag_check(t, passed=True):
    t.do("Head", {"kind": "TAG_CHECK", "passed": passed})


def alarm(t):
    return (t.s["gh_alarm"] or {}).get("text")


def kind(t):
    return (t.s["closed"] or {}).get("kind")


def withdraw(t):
    t.do("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"})


def imported(**kw):
    con = db.migrate(db.connect())
    importer.import_rows(con, [dict({"row": 7, "stage": 8, "title": "t", "owner": "cap", "release": "1.3.3", "src": "release.json", "pr": 5, "tagged": True}, **kw)], "f.json", 1_700_000_000, XE)
    return con


class Con:
    """One imported row, driven through the Ledger."""
    def __init__(self, **kw):
        self.con, self.ts = imported(**kw), 1_700_000_000

    def do(self, by, ev):
        self.ts += 60
        r = ledger.submit(self.con, {"ticket": "7", "event": dict({"seen_ts": self.ts} if ev["kind"] == "ISSUE_OBSERVED" else {}, **ev), "signed_by": by, "order_ref": f"o{self.ts}", "ts": self.ts}, XE)
        assert r["status"] == "accepted", r
        return self

    @property
    def s(self):
        return readapi._ctx(self.con.execute("SELECT * FROM tickets").fetchone())


class Q1NewTagCheck(unittest.TestCase):
    def test_the_old_tag_check_ends_with_the_reopening_and_the_label_is_withheld(self):
        for how in ("REOPEN", "github", "event"):
            with self.subTest(how=how):
                t = XT(8)
                if how != "event":
                    seen(t, "closed")
                if how == "REOPEN":
                    t.do("Head", {"kind": "REOPEN"})
                elif how == "github":
                    seen(t, "open")
                else:
                    t.do("CI", {"kind": "ISSUE_REOPENED"})                                    # TAG.json's own name of the same fact
                self.assertEqual((t.stage, t.s["tag"]["verified"], t.s["tag"]["name"]), (7, None, "v1.3.9"))
                self.assertIsNotNone(t.s["blocked_by"])
                seen(t, "open")
                seen(t, "closed")
                self.assertIsNone(kind(t))
                tag_check(t)
                self.assertEqual((kind(t), alarm(t)), ("shipped", None))                      # the close GitHub showed counts, as before a first tag check

    def test_the_heads_close_of_a_released_row_reopened_needs_it_too(self):
        t = XT(8)
        withdraw(t)
        t.do("Head", {"kind": "REOPEN"})
        seen(t, "closed")
        self.assertIsNone(kind(t))
        tag_check(t)
        self.assertEqual(kind(t), "shipped")

    def test_every_reopening_needs_its_own_and_a_failed_one_is_none(self):
        t = XT(8)
        for _ in range(3):
            seen(t, "closed")
            self.assertEqual(kind(t), "shipped")
            seen(t, "open")
            tag_check(t, False)
            seen(t, "closed")
            self.assertIsNone(kind(t))
            seen(t, "open")
            tag_check(t)

    def test_a_tag_check_that_missed_stays_missed_and_a_row_with_no_tag_reopens(self):
        t = XT(7)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        tag_check(t, False)
        withdraw(t)
        t.do("Head", {"kind": "REOPEN"})
        self.assertIs(t.s["tag"]["verified"], False)
        for step in (2, 7):
            t = XT(step)
            withdraw(t)
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual((t.s["closed"], t.s["tag"]), (None, None))

    def test_a_row_reopened_before_its_tag_check_needs_one_tag_check(self):
        t = XT(7)
        seen(t, "closed")
        seen(t, "open")
        seen(t, "closed")
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        tag_check(t)
        self.assertEqual(kind(t), "shipped")

    def test_the_first_look_open_is_no_reopening(self):
        t = XT(8)
        seen(t, "open")
        seen(t, "open")
        seen(t, "closed")
        self.assertEqual(kind(t), "shipped")

    def test_an_imported_row(self):
        c = Con()
        c.do("Head", {"kind": "TAG_CHECK", "passed": True}).do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"})
        self.assertEqual(c.s["closed"]["kind"], "shipped")
        c.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open"}).do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"})
        self.assertEqual((c.s["closed"], c.s["tag"]["imported"], c.s["stage"]), (None, True, 7))
        c.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(c.s["closed"]["kind"], "shipped")


class Q2NotDone(unittest.TestCase):
    def test_any_case_of_the_word_is_an_alarm_to_the_head_that_stays_with_its_since(self):
        for reason in NOT_DONE:
            with self.subTest(reason=reason):
                t = XT(8)
                seen(t, "closed", reason)
                self.assertEqual((t.s["closed"], t.s["gh_alarm"]["to"], t.s["gh_alarm"]["since"]), (None, "Head", t.ts))
                was = dict(t.s["gh_alarm"])
                t.do("Head", {"kind": "OWNER_SET", "owner": "banner"})
                seen(t, "closed", reason.lower())
                tag_check(t)                                                                # a new tag check does not make it done
                self.assertEqual((t.s["closed"], t.s["gh_alarm"]), (None, was))
                tag_check(t, False)
                t.do("Head", {"kind": "WRONG_TAG"})                                           # no longer delivered: the alarm is not over
                self.assertEqual((t.s["closed"], t.s["gh_alarm"]), (None, was))

    def test_a_merged_row_too_and_the_alarm_is_the_same_through_the_release(self):
        t = XT(7)
        seen(t, "closed", "duplicate")
        was = dict(t.s["gh_alarm"])
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        tag_check(t)
        self.assertEqual((t.stage, t.s["closed"], t.s["gh_alarm"]), (7, None, was))

    def test_a_later_look_with_no_reason_keeps_the_reason(self):
        for empty in (None, "", "  "):
            t = XT(8)
            seen(t, "closed", "not_planned")
            was = dict(t.s["gh_alarm"])
            seen(t, "closed", empty)
            self.assertEqual((t.s["closed"], t.s["gh"]["reason"], t.s["gh_alarm"]), (None, "not_planned", was))
        t = XT(8)
        seen(t, "closed", "not_planned")
        seen(t, "open")
        self.assertIsNone(t.s["gh"]["reason"])
        tag_check(t)
        seen(t, "closed")                                                                    # another close: the old reason is not its reason
        self.assertEqual((kind(t), t.s["gh"]["reason"]), ("shipped", None))

    def test_completed_ends_it_and_a_shipped_row_seen_as_not_planned_is_not_shipped_any_more(self):
        t = XT(8)
        seen(t, "closed", "not_planned")
        seen(t, "closed", "completed")
        self.assertEqual((kind(t), alarm(t)), ("shipped", None))
        seen(t, "closed", "NOT_PLANNED")
        self.assertIsNone(kind(t))
        self.assertEqual(t.s["gh_alarm"]["to"], "Head")

    def test_the_heads_close_ends_the_alarm_and_stands(self):
        t = XT(8)
        seen(t, "closed", "not_planned")
        withdraw(t)
        self.assertEqual((kind(t), alarm(t)), ("withdrawn", None))
        seen(t, "closed", "not_planned")
        self.assertEqual((kind(t), alarm(t)), ("withdrawn", None))
        t.do("Head", {"kind": "REOPEN"})
        tag_check(t)
        self.assertEqual((kind(t), alarm(t)), (None, REOPENED))

    def test_completed_or_no_reason_is_shipped(self):
        for reason in ("completed", "COMPLETED", None, ""):
            t = XT(8)
            seen(t, "closed", reason)
            self.assertEqual((kind(t), alarm(t)), ("shipped", None), reason)
        for reason in ("completed", None):
            t = XT(7)
            seen(t, "closed", reason)
            self.assertEqual((kind(t), alarm(t)), (None, None), reason)

    def test_an_imported_released_row(self):
        for kw in ({}, {"tagged": False}):                                                      # with its release fact; without one
            c = Con(**kw)
            c.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "NOT_PLANNED"})
            self.assertEqual(([r["ticket"] for r in readapi.alarms(c.con)], c.s["closed"]), (["7"], None), kw)


class Q3Looks(unittest.TestCase):
    def reopened(self):
        t = XT(8)
        withdraw(t)
        t.do("Head", {"kind": "REOPEN"})
        return t, t.ts

    def test_a_look_made_before_the_reopen_changes_nothing(self):
        for state in ("open", "closed"):
            for prior in (None, "closed"):
                t = XT(8)
                if prior:
                    seen(t, prior)
                else:
                    withdraw(t)
                t.ts += 600
                t.do("Head", {"kind": "REOPEN"})
                at = t.ts
                tag_check(t)
                was = t.s
                self.assertIn("before the REOPEN", look(t, state, at - 1, "completed"), (state, prior))
                self.assertEqual(t.s, was)

    def test_a_look_of_the_second_of_the_reopen(self):
        t, at = self.reopened()
        self.assertIsNone(look(t, "closed", at))
        self.assertEqual((kind(t), alarm(t)), (None, TIE))
        tag_check(t)
        self.assertEqual((kind(t), alarm(t)), (None, TIE))
        self.assertIsNone(look(t, "closed", at + 1))
        self.assertEqual((kind(t), alarm(t)), ("shipped", None))
        t, at = self.reopened()
        self.assertIsNone(look(t, "open", at))
        self.assertEqual(alarm(t), OPEN7)
        t = XT(8)                                                                            # seen closed before it too: the Head's REOPEN has its own alarm, the same close seen again is no news
        seen(t, "closed")
        t.do("Head", {"kind": "REOPEN"})
        was = dict(t.s["gh_alarm"])
        self.assertIsNone(look(t, "closed", t.ts))
        self.assertEqual((was["text"], t.s["gh_alarm"]), (REOPENED, was))

    def test_two_opposite_looks_are_an_alarm_at_every_stage_until_a_later_look(self):
        for step in (0, 2, 4, 6, 7, 8):
            for a, b in (("closed", "open"), ("open", "closed")):
                with self.subTest(step=step, first=a):
                    t = XT(step)
                    at = t.ts
                    self.assertIsNone(look(t, a, at))
                    self.assertIsNone(look(t, b, at))
                    self.assertEqual((alarm(t), t.s["gh_alarm"]["to"], t.s["closed"]), (TIE, "Head", None))
                    was = dict(t.s["gh_alarm"])
                    self.assertIsNone(look(t, b, at))                                        # seen again in that second: no news
                    self.assertIsNone(look(t, a, at))
                    t.do("Head", {"kind": "OWNER_SET", "owner": "banner"})
                    self.assertEqual((t.s["gh_alarm"], t.s["closed"]), (was, None))
                    self.assertIsNotNone(look(t, a, at - 1))
                    self.assertIsNone(look(t, "open", at + 1))
                    self.assertEqual(alarm(t), OPEN7 if step == 8 else None)

    def test_the_same_look_twice_in_one_second_is_no_tie(self):
        t = XT(8)
        for _ in range(2):
            look(t, "closed", t.ts if t.s["gh"] is None else t.s["gh"]["seen_ts"])
        self.assertEqual((kind(t), alarm(t)), ("shipped", None))

    def test_a_tie_is_not_shipped_by_a_tag_check_and_a_later_close_is(self):
        t = XT(8)
        at = t.ts
        look(t, "open", at)
        look(t, "closed", at)
        tag_check(t)
        self.assertEqual((kind(t), alarm(t)), (None, TIE))
        seen(t, "closed")
        self.assertEqual((kind(t), alarm(t)), ("shipped", None))
        at = t.s["gh"]["seen_ts"]                                                            # shipped, then seen open in the second of the look that closed it
        look(t, "open", at)
        self.assertEqual((kind(t), alarm(t), t.s["tag"]["verified"]), (None, TIE, None))
        seen(t, "closed")
        self.assertIsNone(kind(t))
        tag_check(t)
        self.assertEqual(kind(t), "shipped")

    def test_the_heads_close_stands_through_a_tie_with_its_alarm(self):
        t = XT(2)
        withdraw(t)
        at = t.ts
        look(t, "closed", at)
        self.assertIsNone(alarm(t))
        look(t, "open", at)
        self.assertEqual((kind(t), alarm(t)), ("withdrawn", TIE))
        look(t, "closed", at + 1)
        self.assertEqual((kind(t), alarm(t)), ("withdrawn", None))


class ReleasedAndOpen(unittest.TestCase):
    def test_released_and_seen_open_is_an_alarm_with_its_since_until_closed(self):
        t = XT(8)
        seen(t, "open")
        was = dict(t.s["gh_alarm"])
        self.assertEqual((was["text"], was["to"], was["since"], kind(t)), (OPEN7, "Head", t.ts, None))
        seen(t, "open")
        t.do("Head", {"kind": "OWNER_SET", "owner": "banner"})
        tag_check(t)
        self.assertEqual(t.s["gh_alarm"], was)
        seen(t, "closed")
        self.assertEqual((kind(t), alarm(t)), ("shipped", None))

    def test_below_7_none_and_it_starts_at_the_release_and_ends_when_the_row_drops(self):
        for step in (0, 1, 2, 3, 4, 5, 6, 7):
            t = XT(step)
            seen(t, "open")
            self.assertIsNone(alarm(t), step)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        self.assertIsNone(alarm(t))
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        self.assertEqual((t.stage, alarm(t), t.s["gh_alarm"]["since"]), (7, OPEN7, t.ts))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.stage, alarm(t)), (4, None))

    def test_the_heads_close_has_its_own_alarm_and_an_unseen_issue_none(self):
        t = XT(8)
        self.assertIsNone(alarm(t))
        seen(t, "open")
        withdraw(t)
        self.assertEqual(alarm(t), "closed in the Ledger (withdrawn) but open on GitHub")

    def test_imported_rows_at_7_and_below(self):
        for kw, want in (({}, ["7"]), ({"tagged": False}, ["7"]), ({"stage": 7, "tagged": False}, []), ({"stage": 3}, [])):
            c = Con(**kw)
            self.assertEqual(readapi.alarms(c.con), [])
            c.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open"})
            stage = c.s["stage"]
            self.assertEqual(([r["ticket"] for r in readapi.alarms(c.con)], stage), (want if stage == 7 else [], stage), kw)
        self.assertEqual(stage, 3)


class Replay(unittest.TestCase):
    """An old log is accepted events only: what today's rules close differently must not stop the rebuild."""

    def rebuilt(self, t, extra, stop=False):
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        ts = t.ts
        for n, (by, ev) in enumerate(extra):                                               # as the build before wrote them
            ts = ev.pop("_ts", ts + 60)
            if ev["kind"] == "ISSUE_OBSERVED":
                ev.setdefault("seen_ts", ts)
            con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state) VALUES ('T',?,?,?,?,?,'S7','S7')", (db.canon(ev), by, f"x{n}", ts, db.canon(XE.versions)))
        was = rows(con)[0]
        ledger.rebuild(con, XE)
        if stop:
            return stopped(self, con, was)                                                 # moved with R2 (ALAN 12:47 FINAL): was RuntimeError
        self.assertEqual(ledger.load_state(con, "T")["status"], "active")                  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError (none raised = it folded)
        return readapi._ctx(con.execute("SELECT * FROM tickets").fetchone())

    def o(self, state, **kw):
        return ("CI", dict({"kind": "ISSUE_OBSERVED", "state": state}, **kw))

    RE = ("Head", {"kind": "REOPEN"})
    HE = ("FDE", {"kind": "HEADER_EDITED"})

    def test_a_reopen_of_a_row_the_earlier_rules_shipped_again(self):
        s = self.rebuilt(XT(8), [self.o("closed"), self.o("open"), self.o("closed"), self.RE, self.HE])
        self.assertEqual((s["closed"], s["gh_alarm"]["text"], s["gh"]["overridden"]), (None, REOPENED, True))
        s = self.rebuilt(XT(8), [self.o("closed", reason="not_planned"), self.RE, self.HE])
        self.assertEqual((s["closed"], s["gh_alarm"]["text"]), (None, REOPENED))
        t = XT(8)
        s = self.rebuilt(t, [self.o("open", seen_ts=t.ts), self.o("closed", seen_ts=t.ts), self.RE, self.HE])
        self.assertEqual((s["closed"], s["gh"]["overridden"]), (None, True))

    def test_a_look_made_before_the_reopen_still_folds_and_changes_nothing_and_the_row_stays_open(self):
        t = XT(8)
        withdraw(t)
        t.do("Head", {"kind": "REOPEN"})
        at = t.ts
        s = self.rebuilt(t, [self.o("closed", seen_ts=at - 30)])
        self.assertEqual((s["closed"], s["gh"], s["gh_alarm"]), (None, None, None))
        # shipped by that look under the earlier rules, reopened by the Head, its tag check passed again: a later "closed" was the same close, so the row was open and took more events
        s = self.rebuilt(t, [self.o("closed", seen_ts=at - 30), self.RE, ("Head", {"kind": "TAG_CHECK", "passed": True}), self.o("closed"), self.HE])
        self.assertEqual((s["closed"], s["gh_alarm"]["text"]), (None, REOPENED))

    def test_late_events_on_a_row_the_earlier_rules_had_closed_stop_that_ticket(self):
        """LIMIT (M19687: what does not fold stops, and is never hidden; R2, ALAN 25-11 12:47: that ticket only): on that row, open today, the second late fact has nothing to be about."""
        again = [self.o("closed"), self.o("open"), self.o("closed")]
        for late in (("CI", {"kind": "PR_REVERTED"}), ("Head", {"kind": "WRONG_TAG"})):
            mark = self.rebuilt(XT(8), again + [("CI", {"kind": "PR_REVERTED"}), late, self.RE, self.HE], stop=True)
            self.assertIn("no longer folds", mark["text"])                                  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError
        t = XT(6)                                                                            # the door is as it was
        self.assertIn("nothing is merged", t.refused("CI", {"kind": "PR_REVERTED"}))
        for ev in ({"kind": "WRONG_TAG"}, {"kind": "TAG_CHECK", "passed": True}):
            self.assertIn("no tag observed", t.refused("Head", ev))

    def test_a_reopen_of_a_row_that_was_never_closed_or_seen_stops_it(self):
        self.assertIn("no longer folds", self.rebuilt(XT(8), [self.RE], stop=True)["text"])  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError

    def test_the_door_still_refuses_a_reopen_of_a_row_that_is_not_closed(self):
        self.assertIn("not closed", XT(8).refused("Head", {"kind": "REOPEN"}))

    def test_a_log_of_today_gives_the_same_row(self):
        for build in (lambda t: (seen(t, "closed"), seen(t, "open"), tag_check(t), seen(t, "closed"), t.do("Head", {"kind": "REOPEN"}), seen(t, "closed"), look(t, "open", t.ts)),
                      lambda t: (seen(t, "closed", "NOT_PLANNED"), tag_check(t), seen(t, "closed")),
                      lambda t: (withdraw(t), t.do("Head", {"kind": "REOPEN"}), look(t, "closed", t.ts), tag_check(t))):
            t = XT(8)
            build(t)
            got = self.rebuilt(t, [])
            got.pop("rule_changed", None)
            self.assertEqual(got, t.s)


if __name__ == "__main__":
    unittest.main()
