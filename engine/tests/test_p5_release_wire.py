"""P5 (row 1826, plan C10 extension): the release wiring. After a release is published, each stage-5 ticket in the tag gets, in this order: the ledger event RELEASE_CHECK_PASSED,
the board Release field and Status 6 Released, the issue close with the tag in its comment; only then is (ticket, tag) done. Test 1 and 6 go through the real ledger and the real transitions."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, feed, ledger  # noqa: E402
from bifrost import release_wire  # noqa: E402
from bifrost.collector import Collector  # noqa: E402

TAG = "v2.0.1"
SHA = "c" * 40
PUB = {"tag": TAG, "published": True, "actor": "github-actions[bot]", "when": "2026-11-30T10:00:00+04:00"}


def row(t, sha=SHA):
    return {"ticket": t, "merge_sha": sha}


def chk(released=(), not_in_tag=(), not_checked=()):
    return {"released": list(released), "not_in_tag": [{"ticket": t, "merge_sha": SHA} for t in not_in_tag], "not_checked": [{"ticket": t, "reason": "x"} for t in not_checked],
            "notes": [], "events": []}


class Ledger:
    """The real ledger on an in-memory db; a ledger item goes through the Collector, the feed envelope and ledger.submit."""

    def __init__(self, tickets=("1",)):
        self.con = db.migrate(db.connect())
        self.n = 0
        for t in tickets:
            self.sub(t, "TICKET_CREATED")
            self.sub(t, "READY_CHECK_PASSED", body_hash="h0")
            self.sub(t, "MERGED")

    def sub(self, t, typ, **extra):
        self.n += 1
        return ledger.submit(self.con, {"ticket": t, "source": "t", "source_id": str(self.n), "event": {"type": typ, **extra}, "actor": "x", "role": "Builder", "ts": 1000 + self.n}, writer="Builder")

    def put(self, item):
        evs = Collector().ingest(item["item"])
        out = [ledger.submit(self.con, feed.envelope(e), 1) for e in evs]
        assert [o["status"] for o in out] and all(o["status"] in ("accepted", "duplicate") for o in out), out
        return out

    def stage(self, t):
        r = self.con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
        return r[0] if r else None

    def kinds(self, t):
        return [r[0] for r in self.con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]


class Rec:
    def __init__(self, led=None, fail=()):
        self.items, self.led, self.fail = [], led, list(fail)

    def write(self, item):
        key = (item["kind"], item.get("field"))
        if key in self.fail or item["kind"] in self.fail:
            self.fail = [f for f in self.fail if f not in (key, item["kind"])]      # fails once
            raise OSError("down")
        if item["kind"] == "ledger" and self.led:
            self.led.put(item)
        self.items.append(item)

    def kinds(self):
        return [(i["kind"], i.get("field")) for i in self.items]


class Wire(unittest.TestCase):
    def test_1_a_ticket_in_the_tag_is_passed_through_the_real_ledger_to_stage_6_then_board_then_close(self):
        led = Ledger()
        self.assertEqual(led.stage("1"), 5)
        r = Rec(led)
        rep = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=r.write)
        self.assertEqual(led.stage("1"), 6)
        self.assertEqual(led.kinds("1")[-1], "RELEASE_CHECK_PASSED")
        self.assertEqual(r.kinds(), [("ledger", None), ("board", "release"), ("board", "status"), ("issue_close", None)])
        self.assertEqual(rep["done"], [("1", TAG)])
        self.assertIn(TAG, r.items[-1]["comment"])

    def test_2_a_ticket_not_in_the_tag_gets_failed_stays_5_is_listed_and_retried_at_the_next_tag(self):
        led = Ledger()
        r = Rec(led)
        rep = release_wire.wire_release(PUB, [row("1")], chk(not_in_tag=["1"]), live=True, write=r.write)
        self.assertEqual((led.stage("1"), led.kinds("1")[-1]), (5, "RELEASE_CHECK_FAILED"))
        self.assertEqual((rep["listed"], rep["done"], r.kinds()), (["1"], [], [("ledger", None)]))
        nxt = dict(PUB, tag="v2.0.2")
        rep2 = release_wire.wire_release(nxt, [row("1")], chk(released=["1"]), live=True, write=r.write, done=rep["failed"])
        self.assertEqual((led.stage("1"), rep2["done"]), (6, [("1", "v2.0.2")]))

    def test_3_a_failed_done_check_in_the_tag_sends_the_same_event_and_the_machine_asks_for_a_p0_ticket(self):
        led = Ledger()
        led.sub("1", "MERGE_DONE_CHECK_FAILED")
        got = []
        from bifrost import decide
        orig = ledger.decide
        try:
            ledger.decide = lambda s, ev: got.append(decide.decide(s, ev)) or got[-1]
            release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=Rec(led).write)
        finally:
            ledger.decide = orig
        self.assertEqual(led.stage("1"), 6)
        self.assertEqual(got[-1]["row"], "T32")
        self.assertTrue(got[-1]["effects"]["p0_fix_ticket"])

    def test_4_a_rerun_with_the_same_tag_writes_nothing_twice_and_closes_once(self):
        led = Ledger()
        r = Rec(led)
        rep = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=r.write)
        again = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=r.write, done=rep["done"])
        self.assertEqual((again["writes"], len(r.items)), (0, 4))
        self.assertEqual(sum(1 for i in r.items if i["kind"] == "issue_close"), 1)
        led.put(r.items[0])      # the ledger side: the same event id again is a duplicate, no new row
        self.assertEqual(led.kinds("1").count("RELEASE_CHECK_PASSED"), 1)

    def test_5_a_write_failing_after_the_ledger_moved_redrives_board_and_close_only(self):
        led = Ledger()
        r = Rec(led, fail=[("board", "status")])
        rep = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=r.write)
        self.assertEqual((led.stage("1"), rep["done"], rep["moved"]), (6, [], [("1", TAG)]))
        self.assertEqual(rep["not_checked"][0]["ticket"], "1")
        self.assertNotIn(("issue_close", None), r.kinds())      # nothing after the failed step
        rep2 = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=r.write, moved=rep["moved"])
        self.assertEqual(rep2["done"], [("1", TAG)])
        self.assertEqual([k for k, _ in r.kinds()].count("ledger"), 1)
        self.assertEqual(led.kinds("1").count("RELEASE_CHECK_PASSED"), 1)
        self.assertEqual([k for k, _ in r.kinds()].count("issue_close"), 1)

    def test_5b_a_failed_ledger_write_sends_nothing_after_it(self):
        r = Rec(fail=["ledger"])
        rep = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True, write=r.write)
        self.assertEqual((r.items, rep["done"], rep["moved"]), ([], [], []))
        self.assertEqual(len(rep["not_checked"]), 1)

    def test_6_a_publish_by_the_pipeline_is_accepted_by_the_new_rule_row_and_the_state_stays_5(self):
        led = Ledger()
        out = led.sub("1", "RELEASE_PUBLISHED", hand_tag=False, result="pass", evidence=TAG)
        self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(led.stage("1"), 5)
        hand = led.sub("1", "RELEASE_PUBLISHED", hand_tag=True)
        self.assertEqual(hand["status"], "accepted")
        rows = [r for r in json.loads((Path(__file__).resolve().parents[2] / "rules" / "transitions.json").read_text())["rows"] if r["event"] == "RELEASE_PUBLISHED"]
        self.assertEqual(sorted(r["when"]["hand_tag"] for r in rows), [False, True])

    def test_7_unreadable_git_or_a_missing_merge_sha_is_not_checked_and_nothing_is_written(self):
        r = Rec()
        rep = release_wire.wire_release(PUB, [row("1", None), {"ticket": "2"}, row("3")], chk(released=["1", "2"], not_checked=["3"]), live=True, write=r.write)
        self.assertEqual((r.items, rep["done"], rep["writes"]), ([], [], 0))
        self.assertEqual(sorted(x["ticket"] for x in rep["not_checked"]), ["1", "2", "3"])
        rep2 = release_wire.wire_release(PUB, [row("1")], None, live=True, write=r.write)
        self.assertEqual((r.items, len(rep2["not_checked"])), ([], 1))

    def test_8_board_and_close_come_only_after_the_ledger_event_in_this_order_and_shadow_writes_nothing(self):
        r = Rec()
        release_wire.wire_release(PUB, [row("1"), row("2")], chk(released=["1", "2"]), live=True, write=r.write)
        per = {t: [k for k in r.items if k["ticket"] == t] for t in ("1", "2")}
        for t, items in per.items():
            self.assertEqual([(i["kind"], i.get("field")) for i in items], [("ledger", None), ("board", "release"), ("board", "status"), ("issue_close", None)])
            self.assertEqual((items[1]["value"], items[2]["value"]), (TAG, "6 Released"))
        shadow = Rec()
        rep = release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), write=shadow.write)
        self.assertEqual((shadow.items, rep["shadow"], rep["writes"], rep["done"]), ([], True, 0, []))
        self.assertEqual(len(rep["plan"]), 4)
        with self.assertRaises(release_wire.WireError):
            release_wire.wire_release(PUB, [row("1")], chk(released=["1"]), live=True)
        r2 = Rec()
        rep = release_wire.wire_release({"tag": TAG, "published": False}, [row("1")], chk(released=["1"]), live=True, write=r2.write)
        self.assertEqual((r2.items, len(rep["not_checked"])), ([], 1))


if __name__ == "__main__":
    unittest.main()
