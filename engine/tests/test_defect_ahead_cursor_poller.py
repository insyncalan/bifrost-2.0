"""Row 2335: a saved poller cursor (last_id) ABOVE the newest real event id of page 1 is a wrong state: no event would ever be handed on and the run said unchanged / events=0. It is now a NAMED stop `ahead`
(NOT CHECKED, exit 2 on every caller): nothing handed on, the state is not touched, no silent clamp (Romanoff WO-M69052). One explicit --reset-cursor REASON moves it once to the newest id seen and logs one line.
Every other path (a real gap, a 304, an empty 200, priming, a cursor at or below the newest id) is unchanged. Fixtures of test_poller_413 / test_defect_2237 / test_g11_feed_intake only; no network, no live KV."""
import contextlib
import copy
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import test_g11_feed_intake as base  # noqa: E402
import test_defect_2237 as t37  # noqa: E402
import dume_create_fake  # noqa: E402
from bifrost import poller  # noqa: E402
import feed_events as fe  # noqa: E402
import poll_events  # noqa: E402
from test_w9_4b_poller import Fake, EVENTS, PLAN  # noqa: E402

AHEAD, NEWEST = 5000, t37.NEWEST      # a cursor far above the 2000 .. 1971 of page 1 of t37.cut_fetch


def poll(events, state, **k):
    got = []
    fake = Fake(events, per_page=k.pop("per_page", 2))
    r = poller.poll_once(fake, PLAN, state, got.append, **k)
    return r, got, fake


class Poller(unittest.TestCase):
    def test_a_cursor_above_the_newest_id_is_a_named_stop(self):      # AP1 (poller level): status ahead, 0 events, the named text, the state dict equal to before
        state = {"etag": "old", "last_id": 5000000}
        before = copy.deepcopy(state)
        r, got, fake = poll(EVENTS, state)
        self.assertEqual((r["status"], r["new"], got, state), ("ahead", 0, [], before))
        self.assertEqual(r["why"], "NOT CHECKED: events.list cursor ahead: last_id 5000000 is above the newest id 103 seen, nothing created, the cursor is kept; to move it once: --kv --apply --reset-cursor REASON")
        self.assertEqual((r["old_id"], r["newest_id"], r["oldest_id"]), (5000000, 103, 102))

    def test_a_cursor_at_or_below_the_newest_id_is_unchanged(self):      # AP3: cursor 103 (equal) hands on 0, 101 hands on 2 events: 0 ahead, the same statuses as before
        for last, status, new in ((103, "ok", 0), (101, "ok", 2)):
            state = {"etag": None, "last_id": last}
            r, got, fake = poll(EVENTS, state)
            self.assertEqual((r["status"], r["new"], state["last_id"]), (status, new, 103), last)

    def test_an_empty_200_a_304_and_priming_are_unchanged(self):      # AP5: 3 paths, none says ahead (passes before and after)
        state = {"etag": None, "last_id": AHEAD}
        r, got, fake = poll([], state)      # an empty 200: no real id to compare with
        self.assertEqual((r["status"], state["last_id"]), ("unchanged", AHEAD))
        state = {"etag": "e1", "last_id": AHEAD}
        r, got, fake = poll(EVENTS, state)      # the etag still matches: a 304
        self.assertEqual((r["status"], state["last_id"]), ("unchanged", AHEAD))
        state = {}
        r, got, fake = poll(EVENTS, state)      # priming
        self.assertEqual((r["status"], state["last_id"]), ("primed", 103))

    def test_the_reset_moves_an_ahead_cursor_to_the_newest_id(self):      # AP2 (poller level): reset=True: status reset, last_id = max(ids), etag saved, 0 events
        state = {"etag": "old", "last_id": AHEAD}
        r, got, fake = poll(EVENTS, state, reset=True)
        self.assertEqual((r["status"], r["new"], got, state), ("reset", 0, [], {"etag": "e1", "last_id": 103}))
        self.assertEqual((r["old_id"], r["newest_id"]), (AHEAD, 103))

    def test_a_real_gap_is_still_a_gap(self):      # AP4 pin: a cursor BELOW the oldest id of a full cut window is still gap (the existing 2237 tests run it on every path)
        state = {"etag": "old", "last_id": 1}
        got = []
        r = poller.poll_once(t37.cut_fetch(), t37.PLAN, state, got.append)
        self.assertEqual((r["status"], got, state["last_id"]), ("gap", [], 1))


class Callers(base.Env):
    def setUp(self):
        base.Env.setUp(self)
        self.flag = os.path.join(self.d.name, "live.flag")
        self.log = os.path.join(self.d.name, "runs.log")
        with open(self.flag, "w") as f:
            f.write("live\n")
        self.store_reader = lambda t: None

    save_state, raw, run_path, log_text = (t37.Paths.save_state, t37.Paths.raw, t37.Paths.run_path, t37.Paths.log_text)

    def test_the_callers_exit_2_and_print_the_ahead_line(self):      # AP6 (and AP1, state file bytes): feed_events --kv --apply on both paths and poll_events: exit 2, the AP1 text, the state file untouched, nothing created
        want = poller.AHEAD_LINE % (AHEAD, NEWEST)
        for path in ("apply", "live"):
            with self.subTest(path=path):
                self.store.clear()
                self.save_state({"last_id": AHEAD, "etag": "old"})
                before = self.raw()
                rc, out, err = self.run_path(path)
                self.assertEqual(rc, 2, out)
                self.assertEqual([l for l in out.splitlines() if "cursor ahead" in l], [want])
                self.assertEqual((self.raw(), self.store, self.kvl.guard.calls, os.path.exists(self.log)), (before, {}, [], False))
        sf = os.path.join(self.d.name, "pe.json")
        with open(sf, "w") as f:
            json.dump({"last_id": AHEAD, "etag": "old"}, f)
        with open(sf, "rb") as f:
            before = f.read()
        lines = []
        rc = poll_events.main(["--repo", PLAN, "--state-file", sf], fetch=t37.cut_fetch(), out=lines.append)
        self.assertEqual(rc, 2, lines)
        self.assertTrue(any(want in l for l in lines), lines)
        with open(sf, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_reset_cursor_moves_an_ahead_cursor_to_the_newest_id(self):      # AP2: --reset-cursor on both paths: last_id = newest id seen, ONE log line (old, new, reason), nothing created; the next run polls normally
        for path in ("apply", "live"):
            with self.subTest(path=path):
                self.store.clear()
                self.save_state({"last_id": AHEAD, "etag": "old"})
                rc, out, err = self.run_path(path, ["--reset-cursor", "cursor was set by hand"])
                self.assertEqual(rc, 2, out)
                self.assertEqual(json.loads(self.raw())["last_id"], NEWEST)
                lines = self.log_text().splitlines()
                self.assertEqual(len(lines), 1, lines)
                rec = json.loads(lines[0])
                self.assertEqual((rec["event"], rec["old_id"], rec["new_id"], rec["reason"]), ("reset-cursor", AHEAD, NEWEST, "cursor was set by hand"))
                self.assertIn("reset-cursor: last_id %d -> %d" % (AHEAD, NEWEST), out)
                self.assertEqual((self.store, self.kvl.guard.calls), ({}, []))
                os.unlink(self.log)


if __name__ == "__main__":
    unittest.main()
