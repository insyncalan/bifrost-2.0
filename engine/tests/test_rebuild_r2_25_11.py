"""ALAN's answer R2 (25-11 12:47, M20968, FINAL): "keep (b) for now; what cannot be applied stops that ticket only". X4 (b) stays: a rebuild uses today's rules and lists a changed stage. New: an accepted event that does not fold
(also not by ruling b's _refold) stops its own ticket with its place, no longer the whole file: the other tickets are rebuilt; the row kept is the one that was stored before the rebuild (no column but the snapshot changes; in it: XState's
status "error" and, in rule_changed, {"what": "frozen", "seq", "reason", "text"}); it takes no event until its log folds again.
READINGS: (1) "with its place" = the seq of the event and the refusal, the same words in the row, the read API, the CLI, `rejected` and the importer's report. (2) No stored row (or one that is no object): a row at stage 0 with no evidence
and blocked_by = the place is made, so that the ticket is listed and takes nothing (a CREATED neither). (3) "until somebody decides": the decision is code (or rules) under which the log folds; the next rebuild, or the next event, then takes the
row as its log makes it (as for a row frozen by older code). (4) The read API shows the place as blocked_by. (5) A pause of the sweep is put on a row that can take it. (6) An engine that does not answer still stops the whole rebuild: nothing is known then.
LIMITS: what is sent to a stopped row meanwhile is refused and kept in `rejected`, it does not land by itself; a stopped row that carries an open pause of the sweep cannot take its SWEEP_RESUMED: the sweep rests until the row is decided."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger, readapi, replay, scheduler  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_breaker_item6_25_11 import Base as Breaker  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

BAD = {"kind": "MERGED", "head": "b" * 40, "merge_sha": "x"}              # no such head: refused at every step
OWN = {"kind": "OWNER_SET", "owner": "banner"}
CL, RE = {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"}, {"kind": "REOPEN"}


def put(con, ticket, step):
    t = XT(step)
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"{ticket}o{n}", "ts": ts}, XE)["status"] == "accepted"
    return t


def raw(con, ticket, *events):
    """Events as they stand in an old log, whatever today's machine says of them. -> the seq of each."""
    out = []
    for by, ev in events:
        ts = con.execute("SELECT max(ts) FROM events").fetchone()[0] or 1_700_000_000
        out.append(con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,'{}',NULL,NULL)", (ticket, db.canon(ev), by, f"{ticket}raw{ts + 60}", ts + 60)).lastrowid)
    return out


def rows(con, ticket=None):
    return [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket") if ticket in (None, r["ticket"])]


def ctx(con, t="T"):
    return view(ledger.load_state(con, t))


def marks(con, t="T"):
    return [x for x in ctx(con, t).get("rule_changed") or [] if x["what"] == "frozen"]


def send(con, ev, by="Head", ref="new", t="T", engine=None):
    return ledger.submit(con, {"ticket": t, "event": ev, "signed_by": by, "order_ref": ref, "ts": 1_900_000_000}, engine or XE)


def stopped(case, con, was, t="T"):
    """Rebuilt, ticket `t` is stopped: its stored row (`was`, a row of rows()) is kept, nothing in it half folded, its place is listed, and it takes no event. -> the mark (for the tests that asked for the RuntimeError of the whole file until R2)."""
    now, (mark,) = rows(con, t)[0], marks(con, t)
    case.assertEqual([k for k in was if was[k] != now[k]], ["snapshot"])
    a, b = json.loads(was["snapshot"]), json.loads(now["snapshot"])
    case.assertEqual((b["status"], {k: v for k, v in b["context"].items() if k != "rule_changed"}), ("error", {k: v for k, v in a["context"].items() if k != "rule_changed"}))
    case.assertEqual(con.execute("SELECT ticket FROM events WHERE seq = ?", (mark["seq"],)).fetchone()[0], t)
    case.assertTrue(mark["text"].startswith(f"the row is frozen and its log no longer folds (seq {mark['seq']}): ") and mark["text"].endswith(mark["reason"]), mark)
    r = send(con, OWN, ref="to a stopped row", t=t)
    case.assertEqual((r["status"], r.get("reason"), rows(con, t)[0], con.in_transaction), ("rejected", mark["text"], now, False))
    case.assertIn(t, [x["ticket"] for x in readapi.rule_changed(con)])
    return mark


class Refuses:
    """The machine, under rules that refuse the orders it is told to."""

    def __init__(self, *words):
        self.words = words

    def decide(self, state, by, event, ts, **kw):
        if event.get("kind") in self.words:
            raise Rejected("not today")
        return XE.decide(state, by, event, ts, **kw)

    def __getattr__(self, name):
        return getattr(XE, name)


class Case(unittest.TestCase):
    def file(self, step=4, *after):
        """T whose log has one event that does not fold, and A, Z beside it."""
        con = db.migrate(db.connect())
        put(con, "A", 5)
        put(con, "T", step)
        put(con, "Z", 2)
        seq = raw(con, "T", ("Head", BAD), *after)[0]
        return con, seq


class Stopped(Case):
    def test_the_others_are_rebuilt_and_this_one_keeps_its_stored_row(self):
        con, seq = self.file(4, ("Head", OWN))
        raw(con, "Z", ("Head", OWN))                                                        # what only the log has
        was = rows(con, "T")[0]
        live, again = ledger.rebuild(con, XE)
        self.assertEqual((ctx(con, "Z")["owner"], "error" == ledger.load_state(con, "Z")["status"], ctx(con, "Z").get("rule_changed")), ("banner", False, None))
        now = rows(con, "T")[0]
        self.assertEqual({k for k in was if was[k] != now[k]}, {"snapshot"})
        a, b = json.loads(was["snapshot"]), json.loads(now["snapshot"])
        self.assertEqual((b.pop("status"), list(b.pop("error"))), ("error", ["message"]))
        a.pop("status")
        mark = b["context"].pop("rule_changed")
        self.assertEqual(a, b)                                                              # not half folded: the owner of the event after it is not in it
        self.assertEqual([(x["what"], x["seq"]) for x in mark], [("frozen", seq)])
        self.assertIn(mark[0]["reason"], mark[0]["text"])
        self.assertIn(f"(seq {seq})", mark[0]["text"])
        self.assertTrue(mark[0]["reason"])
        self.assertEqual(([r["ticket"] for r in live], [r["ticket"] for r in again]), (["A", "T", "Z"], ["A", "T", "Z"]))
        self.assertEqual(again[1], now)
        self.assertFalse(con.in_transaction)

    def test_a_later_rebuild_gives_the_same(self):
        con, seq = self.file()
        ledger.rebuild(con, XE)
        was = rows(con)
        live, again = ledger.rebuild(con, XE)
        self.assertEqual((rows(con), live, again), (was, was, was))
        self.assertEqual(len(marks(con)), 1)

    def test_it_takes_no_event_and_says_where(self):
        con, seq = self.file()
        ledger.rebuild(con, XE)
        text = marks(con)[0]["text"]
        was, n = rows(con), con.execute("SELECT count(*) FROM events").fetchone()[0]
        for i, (by, ev) in enumerate((("Head", OWN), ("Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}), ("Head", CL), ("Head", RE), ("CI", {"kind": "MERGE_STATE", "state": "clean"}), ("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}),
                                      ("Scheduler", {"kind": "STUCK_CHECK", "hours": 4}), ("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}))):
            r = send(con, ev, by, f"n{i}")
            self.assertEqual((r["status"], r["reason"]), ("rejected", text), ev)
        self.assertEqual((rows(con), con.execute("SELECT count(*) FROM events").fetchone()[0], con.execute("SELECT count(*) FROM rejected WHERE ticket='T'").fetchone()[0]), (was, n, 8))
        self.assertEqual(send(con, OWN, ref="z", t="Z")["status"], "accepted")

    def test_what_the_row_listed_before_stays_listed_with_it(self):
        con, seq = self.file()
        st = ledger.load_state(con, "T")
        st["context"]["rule_changed"] = [{"what": "late", "seq": 1, "text": "x"}]
        con.execute("UPDATE tickets SET snapshot=? WHERE ticket='T'", (db.canon(st),))
        ledger.rebuild(con, XE)
        self.assertEqual([x["what"] for x in ctx(con)["rule_changed"]], ["late", "frozen"])

    def test_the_first_event_that_does_not_fold_is_the_place(self):
        con, seq = self.file(4, ("Head", BAD), ("Head", {"kind": "NO_SUCH"}))
        ledger.rebuild(con, XE)
        self.assertEqual([x["seq"] for x in marks(con)], [seq])

    def test_the_furthest_it_comes_is_the_place_not_where_it_stops_without_the_late_revert(self):
        con = db.migrate(db.connect())
        put(con, "T", 7)
        got = raw(con, "T", ("Head", CL), ("CI", {"kind": "PR_REVERTED"}), ("Head", RE), ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}), ("Head", BAD))      # (with the revert not landed the read does not fold)
        ledger.rebuild(con, XE)
        self.assertEqual((marks(con)[0]["seq"], send(con, OWN)["reason"]), (got[-1], marks(con)[0]["text"]))

    def test_an_event_after_the_place_makes_no_other_row_of_it(self):
        con, seq = self.file(4, ("Head", {"kind": "CREATED", "hash": "v9", "points": ["AP9"], "author_actor": "x"}), ("Head", OWN))
        was = rows(con, "T")[0]
        ledger.rebuild(con, XE)
        self.assertEqual(stopped(self, con, was)["seq"], seq)

    def test_several_tickets_each_with_its_own_place(self):
        con, seq = self.file()
        other = raw(con, "A", ("Head", {"kind": "NO_SUCH"}))[0]
        ledger.rebuild(con, XE)
        self.assertEqual((marks(con, "T")[0]["seq"], marks(con, "A")[0]["seq"], "unknown event" in marks(con, "A")[0]["reason"], marks(con, "Z")), (seq, other, True, []))

    def test_the_place_where_the_late_revert_cannot_help_either(self):
        con = db.migrate(db.connect())
        put(con, "T", 7)
        got = raw(con, "T", ("Head", CL), ("CI", {"kind": "PR_REVERTED"}), ("Head", RE), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}), ("Head", BAD))
        ledger.rebuild(con, XE)
        self.assertEqual((marks(con)[0]["seq"], send(con, OWN)["reason"]), (got[-1], marks(con)[0]["text"]))
        self.assertEqual(ctx(con)["stage"], 6)                                              # as stored: done check and late revert of the log are not in it
        self.assertIsNone(ctx(con)["done"])

    def test_an_event_that_is_no_object(self):
        for odd in ("5", "null", "[]", '"x"', "{}", '{"kind": 5}'):
            con = db.migrate(db.connect())
            put(con, "T", 4)
            put(con, "A", 5)
            seq = con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts) VALUES ('T',?,'Head','odd',1900000000)", (odd,)).lastrowid
            ledger.rebuild(con, XE)
            self.assertEqual((marks(con)[0]["seq"], marks(con, "A"), send(con, OWN)["reason"]), (seq, [], marks(con)[0]["text"]), odd)

    def test_an_engine_that_does_not_answer_still_stops_it_whole(self):
        class Down(Refuses):
            def decide(self, state, by, event, ts, **kw):
                if event.get("kind") == "OWNER_SET":
                    raise RuntimeError("the machine did not answer")
                return XE.decide(state, by, event, ts, **kw)
        con, _ = self.file()
        raw(con, "Z", ("Head", OWN))
        was = rows(con)
        with self.assertRaisesRegex(RuntimeError, "did not answer"):
            ledger.rebuild(con, Down())
        self.assertEqual((rows(con), con.in_transaction), (was, False))

    def test_the_table_is_as_it_was_made(self):
        con, _ = self.file()
        names = lambda: [tuple(r) for r in con.execute("SELECT type, name, sql FROM sqlite_master WHERE tbl_name='tickets' ORDER BY type, name")]
        was = names()
        ledger.rebuild(con, XE)
        self.assertEqual(names(), was)
        with self.assertRaises(sqlite3.Error):
            con.execute("UPDATE tickets SET stage = 8")


class Stored(Case):
    """What was stored before."""

    def test_a_row_frozen_by_older_code(self):
        con, seq = self.file()
        st = ledger.load_state(con, "T")
        con.execute("UPDATE tickets SET snapshot=? WHERE ticket='T'", (json.dumps(dict(st, status="error", error={"message": "x"})),))
        ledger.rebuild(con, XE)
        self.assertEqual((ctx(con)["stage"], marks(con)[0]["seq"], ledger.load_state(con, "T")["status"]), (st["context"]["stage"], seq, "error"))
        was = rows(con)
        ledger.rebuild(con, XE)
        self.assertEqual(rows(con), was)

    def test_a_context_alone_as_the_older_engine_stored_it(self):
        con, seq = self.file()
        con.execute("UPDATE tickets SET snapshot=? WHERE ticket='T'", (db.canon(ctx(con)),))
        bare = ctx(con)
        ledger.rebuild(con, XE)
        got = dict(ctx(con))
        got.pop("rule_changed")
        self.assertEqual((got, send(con, OWN)["reason"]), (bare, marks(con)[0]["text"]))
        self.assertEqual(set(ledger.load_state(con, "T")), {"status", "error", "context"})

    def test_no_stored_row(self):
        for lost in ("DELETE FROM tickets WHERE ticket='T'", "UPDATE tickets SET snapshot='null' WHERE ticket='T'", "UPDATE tickets SET snapshot='[1]' WHERE ticket='T'", "UPDATE tickets SET snapshot='5' WHERE ticket='T'", "UPDATE tickets SET snapshot='{}' WHERE ticket='T'"):
            con, seq = self.file()
            con.execute(lost)
            ledger.rebuild(con, XE)
            s = ctx(con)
            first = con.execute("SELECT min(ts) FROM events WHERE ticket='T'").fetchone()[0]
            self.assertEqual((s["stage"], s["exists"], s["lint"], s["pr"], s["stage_since"], [x["seq"] for x in marks(con)]), (0, False, None, None, first, [seq]), lost)
            self.assertIn(f"seq {seq}", rows(con, "T")[0]["blocked_by"])
            self.assertEqual(send(con, {"kind": "CREATED", "hash": "v1", "points": ["AP1"]})["reason"], marks(con)[0]["text"], lost)
            was = rows(con)
            ledger.rebuild(con, XE)
            self.assertEqual(rows(con), was)
            self.assertEqual([r["ticket"] for r in readapi.route(con, "/api/rule_changed")[1]["rule_changed"]], ["T"])
            self.assertEqual(readapi.route(con, "/api/ticket/T")[0], 200)
            ledger.rebuild(con, Refuses())                                                  # (the engine makes no difference)
            self.assertEqual(rows(con), was)

    def test_a_first_event_that_does_not_fold(self):
        con = db.migrate(db.connect())
        put(con, "A", 5)
        seq = raw(con, "T", ("Head", OWN))[0]
        ledger.rebuild(con, XE)
        self.assertEqual((marks(con)[0]["seq"], ctx(con)["exists"], ctx(con, "A")["stage"]), (seq, False, 5))

    def test_a_stored_row_that_is_no_object_is_made_again_when_its_log_folds(self):
        for odd in ("null", "[1]", "5", '"x"', "{}"):
            con = db.migrate(db.connect())
            put(con, "T", 4)
            was = rows(con)
            con.execute("UPDATE tickets SET snapshot=?", (odd,))
            ledger.rebuild(con, XE)
            self.assertEqual(rows(con), was, odd)

    def test_a_row_at_a_stage_that_is_no_stage_today_stops_itself_only(self):
        """A file of 24-11 (an id 8): nothing new may hold it, the row kept holds what it held."""
        con, seq = self.file()
        sql = con.execute("SELECT sql FROM sqlite_master WHERE name='tickets_stage_update'").fetchone()[0]
        con.execute("DROP TRIGGER tickets_stage_update")
        con.execute("UPDATE tickets SET stage=8 WHERE ticket='T'")
        con.execute(sql)
        ledger.rebuild(con, XE)
        self.assertEqual((rows(con, "T")[0]["stage"], marks(con)[0]["seq"]), (8, seq))


class FoldsAgain(Case):
    def test_a_rebuild_takes_it_as_its_log_makes_it(self):
        con = db.migrate(db.connect())
        put(con, "T", 4)
        raw(con, "T", ("Head", OWN))
        ledger.rebuild(con, XE)
        good = rows(con)
        ledger.rebuild(con, Refuses("OWNER_SET"))
        self.assertEqual((len(marks(con)), marks(con)[0]["reason"]), (1, "not today"))
        ledger.rebuild(con, XE)
        self.assertEqual(rows(con), good)                                                   # no mark, no error left

    def test_so_does_the_next_event(self):
        con = db.migrate(db.connect())
        put(con, "T", 4)
        raw(con, "T", ("Head", OWN))
        ledger.rebuild(con, Refuses("OWNER_SET"))
        self.assertEqual(send(con, {"kind": "RELEASE_SET", "release": "1.4"}, ref="a", engine=Refuses("OWNER_SET"))["status"], "rejected")
        self.assertEqual(send(con, {"kind": "RELEASE_SET", "release": "1.4"}, ref="b")["status"], "accepted")
        self.assertEqual((ctx(con)["owner"], ctx(con)["release"], marks(con), ledger.load_state(con, "T")["status"]), ("banner", "1.4", [], "active"))
        was = rows(con)
        ledger.rebuild(con, XE)
        self.assertEqual(rows(con), was)


class Shown(Case):
    def test_the_read_api(self):
        con, seq = self.file()
        ledger.rebuild(con, XE)
        text = marks(con)[0]["text"]
        self.assertEqual([(r["ticket"], r["rule_changed"]) for r in readapi.rule_changed(con)], [("T", marks(con))])
        s = readapi.ticket(con, "T")
        self.assertEqual((s["blocked_by"], s["rule_changed"]), (text, marks(con)))
        self.assertEqual([r["ticket"] for r in readapi.tickets(con, blocked="no longer folds")["tickets"]], ["T"])
        self.assertEqual(readapi.ticket(con, "A")["blocked_by"], rows(con, "A")[0]["blocked_by"])
        st = ledger.load_state(con, "A")                                                    # listed for something else: not stopped
        st["context"]["rule_changed"] = [{"what": "late", "seq": 1, "text": "x"}]
        con.execute("UPDATE tickets SET snapshot=? WHERE ticket='A'", (db.canon(st),))
        self.assertEqual(readapi.ticket(con, "A")["blocked_by"], rows(con, "A")[0]["blocked_by"])
        con, seq = self.file()                                                              # at Ready to merge with nothing to wait for it is not shown as free
        put(con, "R", 6)
        raw(con, "R", ("Head", BAD))
        ledger.rebuild(con, XE)
        self.assertEqual((rows(con, "R")[0]["blocked_by"], "no longer folds" in readapi.ticket(con, "R")["blocked_by"]), (None, True))

    def test_the_cli(self):
        con = db.migrate(db.connect())
        put(con, "7", 4)
        seq = raw(con, "7", ("Head", BAD))[0]
        ledger.rebuild(con, XE)
        for tail in ([], ["--apply"]):
            out = []
            self.assertEqual(cli.main(["own", "7", "cap", "--by", "x", *tail], con, XE, out.append, 1_900_000_000), 1)
            self.assertEqual(out, ["REFUSED: row 7: " + marks(con, "7")[0]["text"]])

    def test_replay_mismatches_names_it_each_time(self):
        con, seq = self.file()
        for _ in range(2):
            live, again = ledger.rebuild(con, XE)
            self.assertIn("T: " + marks(con)[0]["text"], replay.mismatches(live, again))
        con = db.migrate(db.connect())
        put(con, "A", 5)
        self.assertEqual(replay.mismatches(*ledger.rebuild(con, XE)), [])

    def test_the_importer_names_it_each_time(self):
        row = {"row": 9, "stage": 3, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5}
        con = db.migrate(db.connect())
        importer.import_rows(con, [row, dict(row, row=10)], "f.json", 1_700_000_000, XE)
        self.assertEqual({k: importer.verify(con, [row, dict(row, row=10)], XE)[k] for k in ("rebuilt_equal", "mismatches")}, {"rebuilt_equal": True, "mismatches": []})
        seq = raw(con, "9", ("Head", BAD))[0]
        for _ in range(2):
            got = importer.verify(con, [row, dict(row, row=10)], XE)
            self.assertEqual((got["rebuilt_equal"], [(m[0], m[1]) for m in got["mismatches"]]), (False, [("9", "log")]))
            self.assertIn(f"seq {seq}", got["mismatches"][0][3])

    def test_the_importers_run_says_it_and_is_no_success(self):
        row = {"row": 9, "stage": 3, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5}
        d = tempfile.mkdtemp()
        rowsf, file = os.path.join(d, "r.json"), os.path.join(d, "n.db")
        Path(rowsf).write_text(json.dumps([row]))
        out = []
        self.assertEqual(importer.main([rowsf, "--db", file, "--apply"], out.append), 0, out)
        con = db.connect(file)
        seq = raw(con, "9", ("Head", BAD))[0]
        con.close()
        for _ in range(2):
            out = []
            self.assertEqual(importer.main([rowsf, "--db", file, "--apply", "--append"], out.append), 1)
            self.assertTrue([x for x in out if "MISMATCH row 9 log" in x and f"seq {seq}" in x], out)
            self.assertTrue([x for x in out if x.startswith("replay equals the table: False")], out)


class Sweep(Case):
    def test_it_is_listed_and_nothing_is_sent_to_it(self):
        con, seq = self.file(4)
        ledger.rebuild(con, XE)
        got = scheduler.run_once(con, 1_700_000_000 + 40 * 3600, XE)
        self.assertEqual((got.get("frozen"), got["rejected"], got["accepted"] > 0), (["T"], 0, True))

    def test_no_log_of_its_build_is_taken(self):
        con = db.migrate(db.connect())
        put(con, "Z", 2)
        t = put(con, "T", 2)
        raw(con, "T", ("Head", BAD))
        ledger.rebuild(con, XE)
        looked = []

        def look(k):
            looked.append(k)
            return {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0}
        got = scheduler.collect_logs(con, t.s["stage_since"] + 7 * 3600, look, XE)
        self.assertEqual((looked, got["rejected"], got["accepted"], got.get("frozen")), (["Z"], 0, 1, ["T"]))

    def test_no_log_of_a_row_that_is_no_object(self):
        for odd in ("null", "[]", "5"):
            con = db.migrate(db.connect())
            put(con, "Z", 2)
            t = put(con, "T", 2)
            con.execute("UPDATE tickets SET snapshot=? WHERE ticket='T'", (odd,))
            got = scheduler.collect_logs(con, t.s["stage_since"] + 7 * 3600, lambda k: None, XE)
            self.assertEqual((got["accepted"], got.get("frozen")), (1, ["T"]), odd)

    def test_a_log_of_a_row_frozen_by_older_code_is_taken_as_its_log_makes_it(self):
        con = db.migrate(db.connect())
        t = put(con, "T", 2)
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(dict(ledger.load_state(con, "T"), status="error", error={"message": "x"})),))
        got = scheduler.collect_logs(con, t.s["stage_since"] + 7 * 3600, lambda k: None, XE)
        self.assertEqual((got["accepted"], got.get("frozen")), (1, None))


class Pause(Breaker):
    """A row that is stopped takes no pause: another one carries it, the sweep is paused all the same."""

    def stop(self, *tickets):
        for t in tickets:
            raw(self.con, t, ("Head", BAD))
        ledger.rebuild(self.con, self.eng)

    def refused_at(self, *tickets):
        for i, t in enumerate(tickets):
            self.refuse(t, self.now - 60 + i)

    def test_the_next_one_that_came_last(self):
        self.stop("T3")
        self.refused_at("T2", "T1", "T3")
        res = self.sweep()
        self.assertEqual((res["paused"], res["rejected"], self.flags("T1")["sweep_pause"]["rows"]), (["T1"], 0, ["T1", "T2", "T3"]))

    def test_any_other_row_when_all_of_them_are(self):
        self.stop("T1", "T2", "T3")
        self.refused_at("T1", "T2", "T3")
        res = self.sweep()
        self.assertEqual((res["paused"], res["rejected"], res["emitted"]), (["T6"], 0, 1))

    def test_none_when_every_row_is(self):
        self.stop("T1", "T2", "T3", "T4", "T5", "T6")
        self.refused_at("T1", "T2", "T3")
        self.assertEqual(self.sweep(), {"emitted": 0, "accepted": 0, "duplicate": 0, "rejected": 0, "frozen": ["T1", "T2", "T3", "T4", "T5", "T6"]})

    def test_a_row_frozen_by_older_code_still_carries_it(self):
        self.con.execute("UPDATE tickets SET snapshot=? WHERE ticket='T3'", (json.dumps(dict(ledger.load_state(self.con, "T3"), status="error", error={"message": "x"})),))
        self.refused_at("T1", "T2", "T3")
        self.assertEqual(self.sweep()["paused"], ["T3"])


if __name__ == "__main__":
    unittest.main()
