"""Mutants of the Python layer (25-11): the mutants that no test caught (28 of an older commit, 983e54a, and 12 that were never run before), each pinned here. The docstring of every test names the mutant and what it pins.
Nothing here is new behaviour: every test is green on the code as it stood, and red on its mutant."""
import copy
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, envelope, importer, ledger, readapi, rulesets, scheduler  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def fresh():
    return db.migrate(db.connect())


def env(ticket, ev, by="Head", ref="o1", ts=100):
    return {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}


def created(ticket="1500", ref="o1", ts=100):
    return env(ticket, {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, ref=ref, ts=ts)


def put(con, ticket, t):
    """Every event of a driven ticket (XT) through the ledger."""
    for i, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, env(ticket, ev, by, f"{ticket}-{i}", ts), XE)
        assert r["status"] == "accepted", r


def row(con, ticket):
    return con.execute("SELECT * FROM tickets WHERE ticket=?", (ticket,)).fetchone()


def edit(con, ticket, change):
    """A stored state as an older build left it: the snapshot of the row is changed by hand, nothing else."""
    snap = json.loads(row(con, ticket)["snapshot"])
    change(view(snap))
    con.execute("UPDATE tickets SET snapshot=? WHERE ticket=?", (db.canon(snap), ticket))


class Engine:
    """Stands in front of the shared engine: refuses, or breaks, the calls `trouble` says (an exception, or None to let the call through)."""

    def __init__(self, trouble):
        self.trouble, self.asked = trouble, []

    def decide(self, state, signed_by, event, ts, **kw):
        self.asked.append(event["kind"])
        e = self.trouble(self.asked)
        if e is not None:
            raise e
        return XE.decide(state, signed_by, event, ts, **kw)

    def __getattr__(self, name):
        return getattr(XE, name)


class Ledger(unittest.TestCase):
    def test_an_event_keeps_the_stage_it_left_and_the_stage_it_reached(self):
        """L05 (from_state None): the log itself says where each event came from; the first event of a row came from nowhere."""
        con = fresh()
        put(con, "1500", XT(1))
        got = [(r["from_state"], r["to_state"]) for r in con.execute("SELECT from_state, to_state FROM events ORDER BY seq")]
        self.assertEqual(got, [(None, "S0"), ("S0", "S0"), ("S0", "S1")])

    def test_an_event_keeps_the_versions_of_the_gate_files_it_was_decided_on(self):
        """L06 (rulesets '{}'): events.rulesets holds the engine's versions, one for each gate."""
        con = fresh()
        ledger.submit(con, created(), XE)
        got = json.loads(con.execute("SELECT rulesets FROM events").fetchone()[0])
        self.assertEqual(got, XE.versions)
        self.assertTrue(set(rulesets.GATES) <= set(got), got)

    def test_an_engine_that_breaks_leaves_no_transaction_open(self):
        """L07 (submit does not roll back): after an error in the engine nothing is open, nothing is written, and the next order goes in."""
        con = fresh()
        with self.assertRaisesRegex(RuntimeError, "worker died"):
            ledger.submit(con, created(), Engine(lambda asked: RuntimeError("worker died")))
        self.assertFalse(con.in_transaction, "the transaction of the failed submit is still open")
        self.assertEqual(con.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.assertEqual(ledger.submit(con, created(), XE)["status"], "accepted")

    def test_a_log_with_an_event_that_no_longer_folds_stops_the_ticket_and_keeps_its_row(self):
        """L09 (rebuild swallows the refusal): a corrupt log is said, with its seq and its ticket, and the live row stays as it was, frozen (R2, ALAN 25-11 12:47; until then: the whole rebuild raised)."""
        con = fresh()
        ledger.submit(con, created(), XE)
        before = rows(con)[0]
        con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts) VALUES ('1500', ?, 'Head', 'bad', 200)", (json.dumps({"kind": "NO_SUCH_EVENT"}),))
        ledger.rebuild(con, XE)
        self.assertEqual(stopped(self, con, before, "1500")["seq"], 2)                                 # moved with R2 (ALAN 12:47 FINAL): was RuntimeError
        self.assertFalse(con.in_transaction)

    def test_the_state_since_column_is_the_time_the_row_entered_its_stage(self):
        """L11 (state_since 0): the column is the ts of the event that moved the stage, not of a later one that did not."""
        con = fresh()
        t = XT(1)
        put(con, "1500", t)
        entered = t.log[-1][2]
        ledger.submit(con, env("1500", {"kind": "OWNER_SET", "owner": "cap", "by": "w"}, ref="later", ts=entered + 500), XE)
        self.assertEqual((row(con, "1500")["stage"], row(con, "1500")["state_since"]), (1, entered))

    def test_the_flags_column_says_pinned_while_the_row_is_pinned(self):
        """L14 (pinned False): tickets.flags.pinned follows the pin, on and off."""
        con = fresh()
        ledger.submit(con, created(), XE)
        flag = lambda: json.loads(row(con, "1500")["flags"])["pinned"]
        self.assertIs(flag(), False)
        self.assertEqual(ledger.submit(con, env("1500", {"kind": "PIN", "reason": "keep", "by": "w", "expires": 4_000_000_000}, ref="p", ts=200), XE)["status"], "accepted")
        self.assertIs(flag(), True)
        ledger.submit(con, env("1500", {"kind": "UNPIN", "reason": "done", "by": "w"}, ref="u", ts=300), XE)
        self.assertIs(flag(), False)

    def test_the_default_engine_is_one_engine(self):
        """L20 (a new engine, so a new node process, each time): two calls give the same one."""
        self.addCleanup(setattr, ledger, "_ENGINE", ledger._ENGINE)      # the one other tests of this process use is put back
        ledger._ENGINE = None
        first = ledger.default_engine()
        second = ledger.default_engine()
        for e in {first, second}:
            self.addCleanup(e.close)
        self.assertIs(second, first)


class Db(unittest.TestCase):
    def test_a_refused_append_leaves_no_transaction_open(self):
        """D04 (append_event does not roll back): the second event of the same order is refused by the index, nothing is open, the next append goes in."""
        con = fresh()
        db.append_event(con, "1500", {"kind": "X"}, "Head", "o1", 100)
        with self.assertRaises(sqlite3.IntegrityError):
            db.append_event(con, "1500", {"kind": "X"}, "Head", "o1", 200)
        self.assertFalse(con.in_transaction, "the transaction of the refused append is still open")
        db.append_event(con, "1500", {"kind": "X"}, "Head", "o2", 300)
        self.assertEqual([r[0] for r in con.execute("SELECT ts FROM events ORDER BY seq")], [100, 300])


class Envelope(unittest.TestCase):
    def test_a_refusal_with_no_usable_time_is_stamped_with_now(self):
        """E07 (a ts below 1 is kept): `rejected` gets the writer's ts only when it is above 0, else `now`."""
        for ts, kept in ((0, 777), (-3, 777), (1, 1)):
            with self.subTest(ts=ts):
                con = fresh()
                envelope.submit(con, dict(created(), ts=ts, signed_by="nobody"), now=777)
                self.assertEqual(con.execute("SELECT ts FROM rejected").fetchone()[0], kept)

    def test_an_empty_signer_is_missing_not_a_wrong_role(self):
        """E11 (only None counts as missing): the refusal says what is wrong with the envelope."""
        for who in ("", None):
            with self.subTest(who=who):
                self.assertEqual(envelope.problems(dict(created(), signed_by=who)), ["signed_by is missing"])


class Importer(unittest.TestCase):
    def imported(self, *rows, ts=1000, engine=None, **kw):
        con = fresh()
        try:
            return con, importer.import_rows(con, list(rows), "copy.json", ts, engine or XE, **kw)
        except Exception as e:  # noqa: BLE001
            self.fail(f"one bad row stopped the whole import: {e!r}")

    def test_the_old_stages_end_at_8(self):
        """I03 (0 to 9): an old stage 9 does not exist: rejected by name before anything is written, 8 is taken."""
        self.assertEqual(importer.check({"row": 1500, "stage": 8}), ("1500", []))
        self.assertEqual(importer.check({"row": 1500, "stage": 9}), ("1500", ["stage 9 is not a whole number from 0 to 8"]))
        con, out = self.imported({"row": 1500, "stage": 9, "release": "1.3.5"})
        self.assertEqual((out["rejected"], con.execute("SELECT count(*) FROM events").fetchone()[0]), ([("1500", ["stage 9 is not a whole number from 0 to 8"])], 0))

    def test_a_row_that_says_its_read_was_not_green_shows_4(self):
        """I05 (any recorded value counts as green): an old 5 or 6 shows 5 only for true; false, a word, 1 do not, and the machine says the same."""
        for green, shows in ((True, 5), (False, 4), ("yes", 4), (1, 4), (None, 4)):
            for st in (5, 6):
                with self.subTest(green=green, stage=st):
                    r = {"row": 1500, "stage": st, "release": "1.3.5", "read_green_head": green}
                    self.assertEqual(importer.stage_now(r), shows)
                    con, _ = self.imported(r)
                    self.assertEqual(row(con, "1500")["stage"], shows)
                    self.assertEqual(importer.verify(con, [r], XE)["mismatches"], [])

    def test_a_release_group_of_one_number_is_not_a_real_release(self):
        """I07 (one number is enough): 7 is skipped and listed, 1.3 is imported."""
        con, out = self.imported({"row": 1500, "stage": 1, "release": "7"}, {"row": 1501, "stage": 1, "release": "1.3"})
        self.assertEqual(([t for t, _ in out["skipped"]], out["imported"]), (["1500"], 1))
        self.assertIsNone(row(con, "1500"))

    def test_pr_0_is_no_pr(self):
        """I09 (0 is a PR): the number 0 names no merged PR: the last of `prs` is used, or none."""
        self.assertEqual(importer.merged_pr({"pr": 0, "prs": [11, 12]}), 12)
        self.assertIsNone(importer.merged_pr({"pr": 0}))
        self.assertEqual(importer.evidence_for({"stage": 7, "pr": 0, "release": "1.3.5"}), ([], "no merged PR in the row (pr and prs hold none)"))

    def test_a_row_whose_created_event_is_refused_is_listed_and_the_next_row_goes_on(self):
        """I15 (the refusal of CREATED is not looked at): the refused row is reported with the reason, nothing more is sent for it, the next row is imported."""
        e = Engine(lambda asked: Rejected("not today") if len(asked) == 1 else None)
        con, out = self.imported({"row": 1500, "stage": 1, "release": "1.3.5"}, {"row": 1501, "stage": 1, "release": "1.3.5"}, engine=e)
        self.assertEqual((out["rejected"], out["imported"]), ([("1500", ["not today"])], 1))
        self.assertEqual(e.asked, ["CREATED", "CREATED", "MIGRATED"])
        self.assertIsNone(row(con, "1500"))

    def test_the_hand_over_report_counts_imported_rows_only(self):
        """I21 (rows born here are read too): a row that was never imported is in no count of the report."""
        con, _ = self.imported({"row": 1500, "stage": 3, "release": "1.3.5"})
        put(con, "1600", XT(3))
        try:
            d = importer.drops(con, XE)
        except Exception as e:  # noqa: BLE001
            self.fail(f"a row that was never imported stopped the report: {e!r}")
        self.assertEqual((d["rows"], d["dropping"], d["staying"], d["dropped_rows"]), (1, 1, 0, [("1500", 3, 0)]))

    def test_in_a_keyed_copy_the_rows_own_number_wins_over_the_key(self):
        """I25 (the key always wins): {key: row} uses the row's own `row` when it has one, and the key when it has none."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "copy.json")
            Path(p).write_text(json.dumps({"a": {"row": 1500, "stage": 1}, "1501": {"stage": 2}}), encoding="utf-8")
            self.assertEqual([r["row"] for r in importer.load_rows(p)], [1500, "1501"])


class ReadApi(unittest.TestCase):
    def test_a_page_never_holds_more_than_500(self):
        """R01 (5000): the limit asked for is cut at 500, for tickets and for rejected events, and the answer says so."""
        con = fresh()
        self.assertEqual(readapi.tickets(con, limit=501)["limit"], 500)
        self.assertEqual(readapi.tickets(con, limit=500)["limit"], 500)
        con.executemany("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (1, '1500', 'Head', ?, '{}')", [(str(i),) for i in range(501)])
        self.assertEqual(len(readapi.rejected(con, limit=10_000)), 500)

    def test_the_blocked_filter_reads_any_letter_case(self):
        """R05 (the filter's case counts): the same words in other letters find the same row."""
        con = fresh()
        ledger.submit(con, created(), XE)
        why = row(con, "1500")["blocked_by"]
        self.assertNotEqual(why.swapcase(), why)
        for words in (why, why.upper(), why.lower(), why.swapcase()):
            with self.subTest(words=words):
                self.assertEqual([r["ticket"] for r in readapi.tickets(con, blocked=words)["tickets"]], ["1500"])
        self.assertEqual(readapi.tickets(con, blocked="no such words")["tickets"], [])

    def test_the_newest_refusal_is_first_and_a_limit_keeps_the_newest(self):
        """R07 (oldest first)."""
        con = fresh()
        for i in range(3):
            envelope._reject(con, created(), [f"why {i}"], 100 + i)
        self.assertEqual([r["reason"] for r in readapi.rejected(con)], ["why 2", "why 1", "why 0"])
        self.assertEqual([r["reason"] for r in readapi.rejected(con, limit=1)], ["why 2"])

    def test_the_read_gate_is_open_at_4_and_approved_at_5(self):
        """R09 (READ reached at 4): a row In reads (4) has no read: not for the row, not in the counts."""
        con = fresh()
        put(con, "1504", XT(4))
        put(con, "1505", XT(5))
        self.assertEqual((row(con, "1504")["stage"], row(con, "1505")["stage"]), (4, 5))
        self.assertIs(readapi.ticket(con, "1504")["gates"]["READ"], False)
        self.assertIs(readapi.ticket(con, "1505")["gates"]["READ"], True)
        self.assertEqual(readapi.gates(con)["per_gate"]["READ"], {"approved": 1, "open": 1})

    def test_a_loop_escalation_stored_before_visible_to_is_seen_by_wanda(self):
        """R13 (nobody): ruling 25-11 00:35, every escalation is visible to wanda, also one stored without the field; a stored list is shown as it is."""
        con = fresh()
        ledger.submit(con, created(), XE)
        old = {"to": "Head", "since": 100, "action": "look"}
        for stored, shown in ((old, ["wanda"]), (dict(old, visible_to=["wanda", "Head"]), ["wanda", "Head"])):
            edit(con, "1500", lambda s: s.update(loops={"2": {"escalated": stored}}))
            got = [e for e in readapi.escalations(con) if e["kind"] == "loop"]
            self.assertEqual([(e["loop_stage"], e["to"], e["visible_to"]) for e in got], [(2, "Head", shown)])

    def test_no_answer_of_the_read_api_is_stored_by_a_browser(self):
        """R17 (no Cache-Control): a page asked twice shows the state now, for an answer, an error and a refused method."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.db")
            db.migrate(db.connect(p)).close()
            srv = readapi.make_server(p)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = "http://127.0.0.1:%d" % srv.server_address[1]
                for path, method in (("/api/health", "GET"), ("/api/nothing", "GET"), ("/api/health", "POST")):
                    with self.subTest(path=path, method=method):
                        try:
                            r = urllib.request.urlopen(urllib.request.Request(base + path, method=method), timeout=10)
                        except urllib.error.HTTPError as e:
                            r = e
                        with r:
                            self.assertEqual(r.headers.get("Cache-Control"), "no-store")
            finally:
                srv.shutdown()
                srv.server_close()


class Cli(unittest.TestCase):
    def setUp(self):
        self.con = fresh()
        ledger.submit(self.con, created(), XE)

    def run_(self, *argv, engine=None, con=None, now=1000):
        lines = []
        try:
            rc = cli.main(list(argv), con=con or self.con, engine=engine or XE, out=lines.append, now=now)
        except Exception as e:  # noqa: BLE001
            self.fail(f"the command ended with an error, not an answer: {e!r}")
        return rc, "\n".join(lines)

    def events(self):
        return self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def ctx(self):
        return view(ledger.load_state(self.con, "1500"))

    def keeper(self, open_prs=None, closed=None):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"open_prs": open_prs or {}, "closed_prs": closed or {}}, f)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def test_one_argument_too_many_is_refused(self):
        """C01 (only too few is refused): an extra word is never dropped in silence."""
        rc, out = self.run_("own", "1500", "cap", "banner", "--by", "w", "--apply")
        self.assertEqual((rc, out), (1, "REFUSED: expected 2 positional arguments after the row, got 3"))
        self.assertEqual(self.events(), 1)
        self.assertEqual(self.run_("own", "1500", "--by", "w")[1], "REFUSED: expected 2 positional arguments after the row, got 1")

    def test_a_flag_is_never_the_value_of_the_flag_before_it(self):
        """C03 (the next word is the value, whatever it is): `--by --apply` is refused: nobody is called --apply, and the write is not lost either."""
        rc, out = self.run_("own", "1500", "cap", "--by", "--apply")
        self.assertEqual((rc, out), (1, "REFUSED: --by needs a value"))

    def test_a_correct_on_a_pinned_row_is_told_of_the_pin_and_who_set_it(self):
        """C05 (no word of the pin): without --pin the answer names the pin and how to go on, whatever stage was typed."""
        self.run_("correct", "1500", "0", "--reason", "keep", "--by", "w", "--pin", "--expires", "4000000000", "--apply")
        self.assertTrue(self.ctx()["pinned"])
        for st in ("0", "3"):
            with self.subTest(stage=st):
                rc, out = self.run_("correct", "1500", st, "--reason", "other", "--by", "x")
                # moved with 4.4 (Wanda 26-11 07:37): was "REFUSED: row 1500: row 1500 is pinned (by w): give --pin to re-pin, or unpin it first"
                self.assertEqual((rc, out), (1, "REFUSED: row 1500: row 1500 is pinned (owner Head, by w): give --pin to re-pin, or unpin it first"))

    def test_an_old_pr_that_is_open_is_not_replaced_even_when_the_copy_also_lists_it_closed(self):
        """C13 (open is not looked at): the refusal says the old PR is open; a reopened PR still in closed_prs is open, not free to replace."""
        new, old = {"title": "Row 1500: new", "body": ""}, {"title": "Row 1500: old", "body": ""}
        self.run_("setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", self.keeper({"1600": old}), "--apply")
        self.assertEqual(self.ctx()["ledger_pr"], 1600)
        for closed in ({}, {"1600": dict(old, merged_at=None)}):
            with self.subTest(closed=closed):
                rc, out = self.run_("setpr", "1500", "1601", "--by", "w", "--why", "t", "--keeper", self.keeper({"1600": old, "1601": new}, closed), "--apply")
                self.assertEqual((rc, out), (1, "REFUSED: row 1500: old PR 1600 is still open: not replaced"))
                self.assertEqual(self.ctx()["ledger_pr"], 1600)

    def test_an_old_pr_the_copy_does_not_know_is_not_checked_and_not_replaced(self):
        """C15 (unknown is not looked at)."""
        self.run_("setpr", "1500", "1600", "--by", "w", "--why", "t", "--keeper", self.keeper({"1600": {"title": "Row 1500: old"}}), "--apply")
        rc, out = self.run_("setpr", "1500", "1601", "--by", "w", "--why", "t", "--keeper", self.keeper({"1601": {"title": "Row 1500: new"}}), "--apply")
        self.assertEqual((rc, out), (1, "REFUSED: row 1500: old PR 1600 is not in the Keeper data: NOT CHECKED"))
        self.assertEqual(self.ctx()["ledger_pr"], 1600)


    def test_a_ledger_that_another_writer_holds_is_a_conflict_exit_3(self):
        """C23 (exit 1, as if refused): 3 means nothing was written and it can be tried again; a refusal is 1."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.db")
            mine, other = db.migrate(db.connect(p)), db.connect(p)
            try:
                ledger.submit(mine, created(), XE)
                mine.execute("PRAGMA busy_timeout = 20")
                other.execute("BEGIN IMMEDIATE")
                rc, out = self.run_("own", "1500", "cap", "--by", "w", "--apply", con=mine)
                other.execute("ROLLBACK")
                self.assertEqual((rc, out), (3, "CONFLICT: row 1500 changed while writing; nothing written, try again (database is locked)"))
                self.assertEqual(mine.execute("SELECT count(*) FROM events").fetchone()[0], 1)
                self.assertEqual(self.run_("own", "1500", "cap", "--by", "w", "--apply", con=mine)[0], 0)
            finally:
                mine.close()
                other.close()

    def test_a_row_is_a_number_even_when_the_ledger_holds_the_word(self):
        """C27 (any word is a row): the first argument is refused for what it is, before the ledger is asked, so a ticket that is not a row is never written by these commands."""
        ledger.submit(self.con, created("T1", ref="t1"), XE)
        rc, out = self.run_("own", "T1", "cap", "--by", "w", "--apply")
        self.assertEqual((rc, out), (1, "REFUSED: first argument must be the row number"))
        self.assertEqual(self.events(), 2)

    def test_a_write_the_ledger_refuses_is_not_reported_as_done(self):
        """C29 (any answer but duplicate is OK): the state moved between the dry check and the write, the ledger refuses: REFUSED with its reason, exit 1."""
        e = Engine(lambda asked: Rejected("moved meanwhile") if len(asked) == 2 else None)
        rc, out = self.run_("own", "1500", "cap", "--by", "w", "--apply", engine=e)
        self.assertEqual((rc, out), (1, "REFUSED: row 1500: moved meanwhile"))
        self.assertEqual((e.asked, self.events()), (["OWNER_SET", "OWNER_SET"], 1))

    def test_a_merged_pr_is_looked_up_among_the_closed_ones(self):
        """C31 (only the open ones): a PR that is closed and merged can be set; one that is closed and not merged cannot, and is said so."""
        k = self.keeper({}, {"1700": {"title": "Row 1500: x", "merged_at": "2026-11-01"}, "1701": {"title": "Row 1500: x", "merged_at": None}})
        self.assertEqual(self.run_("setpr", "1500", "1701", "--by", "w", "--why", "t", "--keeper", k, "--apply"), (1, "REFUSED: row 1500: PR 1701 is closed and not merged"))
        rc, out = self.run_("setpr", "1500", "1700", "--by", "w", "--why", "t", "--keeper", k, "--apply")
        self.assertEqual((rc, self.ctx()["ledger_pr"]), (0, 1700), out)


class Rulesets(unittest.TestCase):
    """Each wrong value stands alone in a shipped file, so the answer is that one problem and nothing else."""

    def body(self, gate, change):
        b = copy.deepcopy(rulesets.load_all()[gate])
        change(b)
        return rulesets.validate(b)

    def test_true_is_not_a_whole_hour(self):
        """V23 (true is taken, as 1): a timer is a number of hours."""
        for v in (True, False):
            with self.subTest(v=v):
                self.assertEqual(self.body("BUILDER", lambda b: b["timers"].update(check_every_h=v)), ["timers must be an object of whole hours"])
        self.assertEqual(self.body("BUILDER", lambda b: b["timers"].update(check_every_h=1)), [])

    def test_a_size_band_has_both_its_numbers(self):
        """V25 (split_over is not looked at): a band without the number that refuses a PR is refused, whichever of the two is missing or not a number."""
        why = ["size_band must have whole numbers normal_under and split_over"]
        for band in ({"normal_under": 400}, {"split_over": 800}, {"normal_under": 400, "split_over": "800"}, {"normal_under": 400, "split_over": None}):
            with self.subTest(band=band):
                self.assertEqual(self.body("PT_MAP_CI", lambda b: b.update(size_band=band)), why)
        self.assertEqual(self.body("PT_MAP_CI", lambda b: b.update(size_band={"normal_under": 400, "split_over": 800})), [])


class Scheduler(unittest.TestCase):
    def kinds(self, s, after, **kw):
        return [e["event"]["kind"] for e in scheduler.due("T", s, s["stage_since"] + int(after), **kw)]

    def test_a_released_row_has_no_stuck_clock(self):
        """S07 (3 to 7): stage 7 is the end: no check and no alert however long it stands there."""
        s = XT(8).s
        self.assertEqual(s["stage"], 7)
        for h in (4, 8, 12, 500):
            self.assertEqual(self.kinds(s, h * H), [])

    def test_a_ticket_that_does_not_exist_is_owed_nothing(self):
        """S09 (exists is not looked at): a stored state that is not a ticket of the machine gets no alert, and a row of the 1.4 scaffold (no such field at all) does not stop the sweep of the others."""
        s = copy.deepcopy(XT().s)
        self.assertEqual(self.kinds(s, 5 * H), ["UNASSIGNED_ALERT"])
        self.assertEqual(self.kinds(dict(s, exists=False), 5 * H), [])
        con = fresh()
        envelope.submit(con, env("1499", {"kind": "X", "set": {"a": 1}}))
        ledger.submit(con, created("1500", ts=100), XE)
        try:
            got = scheduler.run_once(con, 100 + 5 * H, XE)
        except KeyError as e:
            self.fail(f"the row that is not a ticket stopped the sweep: {e!r}")
        self.assertEqual((got["emitted"], got["accepted"]), (1, 1))

    def test_only_a_row_in_building_is_chased(self):
        """S15 (every stage from 2): where a file gives another stage quiet hours the row there stalls, and is not chased (the machine refuses a chase outside 2)."""
        for step, kinds in ((2, ["STALLED", "CHASE"]), (3, ["STALLED"]), (4, ["STALLED"])):
            s = XT(step).s
            got = [e["event"]["kind"] for e in scheduler.stalled_and_chase("T", s, s["stage_since"] + 3 * H, {2: 2, 3: 2, 4: 2})]
            self.assertEqual((s["stage"], got), (step, kinds))

    def test_only_stage_1_waits_for_a_builder(self):
        """S17 (every later stage waits too): the balance counts rows at 1 as waiting and rows at 2 under their builder; a row past the build is in neither."""
        rep = scheduler.balance([XT(n).s for n in (0, 1, 1, 2, 3, 4, 5, 7, 8)])
        self.assertEqual((rep["waiting_in_stage_1"], rep["per_fde"]), (2, {"fde-9": 1}))

    def test_a_cut_is_alerted_only_for_a_row_that_is_merged_or_released(self):
        """S23 (from 5): the cut of a row that went back (a revert) is not alerted; at 6 it is."""
        t = XT(7)
        t.do("Head", {"kind": "CUT_STARTED", "cut": "1.3.9"})
        started = t.s["flags"]["cut"]["started"]
        self.assertEqual(t.stage, 6)
        for stage, told in ((5, False), (6, True), (7, True)):
            with self.subTest(stage=stage):
                got = [e["event"]["kind"] for e in scheduler.due("T", dict(t.s, stage=stage), started + 6 * H)]
                self.assertEqual("CUT_ALERT" in got, told, got)

    def test_the_report_line_of_a_super_alert_says_so(self):
        """S33 (the two words are swapped): super goes to the Head by name, an alert is an alert."""
        ev = {"kind": "STUCK_ALERT", "hours": 12, "stage": 4}
        self.assertEqual(scheduler.line(dict(ev, level="super"), "1500"), "ticket 1500: stuck 12 h in stage 4: SUPER ALERT to the Head")
        self.assertEqual(scheduler.line(dict(ev, level="alert"), "1500"), "ticket 1500: stuck 12 h in stage 4: alert")


if __name__ == "__main__":
    unittest.main()
