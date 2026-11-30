"""G13 F4: the release trigger. A RELEASE_PUBLISHED event (not a draft) starts wire_release for its tag; a feed backstop starts it for the newest published tag when the event
never came. Shadow unless live is exactly True with a writer. Test 8 goes through the real ledger to stage 6."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_p5_release_wire import Ledger, Rec, TAG, SHA, chk  # noqa: E402
from bifrost import release_trigger  # noqa: E402

WHEN = "2026-11-30T10:00:00+04:00"
EV = {"type": "RELEASE_PUBLISHED", "evidence": TAG, "actor": "github-actions[bot]", "when": WHEN}
FACT = {"tag": TAG, "published": True, "actor": "github-actions[bot]", "when": WHEN}


def tk(sha=SHA, stage=5):
    ev = [{"kind": "TICKET_CREATED"}, {"kind": "MERGED", "evidence": sha}] if sha else [{"kind": "TICKET_CREATED"}, {"kind": "MERGED", "evidence": None}]
    return {"stage": stage, "events": ev}


class Checked:
    def __init__(self, res):
        self.res, self.calls = res, []

    def __call__(self, tag, rows):
        self.calls.append((tag, [r["ticket"] for r in rows]))
        return self.res


class Trigger(unittest.TestCase):
    def test_1_the_event_path_runs_the_wire_once_for_its_tag(self):
        r, c = Rec(), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([EV, dict(EV)], {"1": tk(), "2": tk(stage=6)}, None, set(), c, live=True, write=r.write)
        self.assertEqual(c.calls, [(TAG, ["1"])])
        self.assertEqual((rep["trigger"], rep["tag"], rep["done"], rep["writes"]), ("event", TAG, [("1", TAG)], 4))

    def test_2_the_backstop_runs_when_the_event_is_missing(self):
        r, c = Rec(), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([{"type": "CI_RESULT"}], {"1": tk()}, FACT, set(), c, live=True, write=r.write)
        self.assertEqual((rep["trigger"], rep["done"], len(r.items)), ("backstop", [("1", TAG)], 4))

    def test_3_the_backstop_does_nothing_when_everything_is_done(self):
        r, c = Rec(), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([], {"1": tk()}, FACT, {("1", TAG)}, c, live=True, write=r.write)
        self.assertEqual((rep["trigger"], c.calls, r.items, rep["writes"]), (None, [], [], 0))
        rep = release_trigger.release_tick([], {"1": tk()}, {"tag": TAG, "published": False}, set(), c, live=True, write=r.write)
        self.assertEqual((rep["trigger"], c.calls), (None, []))

    def test_4_a_draft_release_is_ignored(self):
        r, c = Rec(), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([dict(EV, draft=True)], {"1": tk()}, None, set(), c, live=True, write=r.write)
        self.assertEqual((rep["trigger"], c.calls, r.items), (None, [], []))

    def test_5_shadow_writes_nothing_and_live_needs_a_writer(self):
        r, c = Rec(), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([EV], {"1": tk()}, None, set(), c, write=r.write)
        self.assertEqual((rep["shadow"], r.items, rep["done"], len(rep["plan"])), (True, [], [], 4))
        rep = release_trigger.release_tick([EV], {"1": tk()}, None, set(), c, live="yes", write=r.write)
        self.assertEqual((rep["shadow"], r.items), (True, []))
        with self.assertRaises(Exception):
            release_trigger.release_tick([EV], {"1": tk()}, None, set(), c, live=True)

    def test_6_a_missing_merge_sha_is_not_checked_and_so_is_an_unread_check(self):
        r, c = Rec(), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([EV], {"1": tk(sha=None)}, None, set(), c, live=True, write=r.write)
        self.assertEqual((r.items, rep["done"], [x["ticket"] for x in rep["not_checked"]]), ([], [], ["1"]))
        rep = release_trigger.release_tick([EV], {"1": tk()}, None, set(), Checked(None), live=True, write=r.write)
        self.assertEqual((r.items, rep["done"], len(rep["not_checked"])), ([], [], 1))

        def boom(tag, rows):
            raise OSError("git down")
        rep = release_trigger.release_tick([EV], {"1": tk()}, None, set(), boom, live=True, write=r.write)
        self.assertEqual((r.items, len(rep["not_checked"])), ([], 1))

    def test_7_a_rerun_of_the_same_tag_does_not_duplicate_and_a_failed_write_is_retried(self):
        r, c = Rec(fail=[("board", "status")]), Checked(chk(released=["1"]))
        rep = release_trigger.release_tick([EV], {"1": tk()}, FACT, set(), c, live=True, write=r.write)
        self.assertEqual((rep["done"], rep["moved"]), ([], [("1", TAG)]))
        rep2 = release_trigger.release_tick([EV], {"1": tk()}, FACT, set(), c, live=True, write=r.write, moved=rep["moved"])
        self.assertEqual(rep2["done"], [("1", TAG)])
        n = len(r.items)
        rep3 = release_trigger.release_tick([EV], {"1": tk()}, FACT, set(rep2["done"]), c, live=True, write=r.write)
        self.assertEqual((rep3["writes"], len(r.items), rep3["trigger"]), (0, n, None))
        self.assertEqual(sum(1 for i in r.items if i["kind"] == "ledger"), 1)

    def test_8_end_to_end_through_the_real_ledger_one_ticket_reaches_stage_6(self):
        led = Ledger()
        r = Rec(led)
        sha = led.con.execute("SELECT evidence FROM event_log WHERE ticket='1' AND kind='MERGED'").fetchone()[0]
        self.assertEqual(sha, None)      # the helper's MERGED carries no sha: give it a real one the way the collector does
        led.sub("2", "TICKET_CREATED")
        led.sub("2", "READY_CHECK_PASSED", body_hash="h0")
        led.sub("2", "MERGED", evidence=SHA, result="pass")
        rows = led.con.execute("SELECT kind, evidence FROM event_log WHERE ticket='2' ORDER BY seq").fetchall()
        tickets = {"2": {"stage": led.stage("2"), "events": [{"kind": k, "evidence": e} for k, e in rows]}}
        self.assertEqual(led.stage("2"), 5)
        rep = release_trigger.release_tick([EV], tickets, None, set(), Checked(chk(released=["2"])), live=True, write=r.write)
        self.assertEqual((led.stage("2"), rep["done"]), (6, [("2", TAG)]))
        self.assertEqual(led.kinds("2")[-1], "RELEASE_CHECK_PASSED")


if __name__ == "__main__":
    unittest.main()
