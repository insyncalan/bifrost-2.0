"""P3-02 and P3-05 (docs/plan-boxes-p1-p3-p5-p6/done.json): the shape of engine/rules/sweep.json and the rungs no other test names; who is told, live or by the retro feed.
Design: "Hourly rungs" of each stage, "Daily retro" (feed by 04:00 Dubai, retro cut 05:00, live only where the live role must act). The rules file is read as it ships; nothing is changed.
The two roles are read from the rules file itself: the live role is its "live" entry, the feed role is the other role its escalate lists name."""
import datetime
import json
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))

from test_p3_sweep import Case, H, T0  # noqa: E402

FIELDS = {"stage", "hour", "gather", "act", "verify", "action"}


def shipped():
    return json.loads((ENGINE / "rules" / "sweep.json").read_text(encoding="utf-8"))


def escalations(rules):
    """{(stage, hour as json, side): escalate list} for every rung side that names anyone."""
    got = {}
    for r in rules["rungs"]:
        for side in ("pass", "fail"):
            to = r["action"].get(side, {}).get("escalate")
            if to:
                got[(r["stage"], json.dumps(r["hour"], sort_keys=True), side)] = to
    return got


def roles():
    """(live_role, feed_role) as the rules file holds them: one live role, one more role in the escalate lists, no third."""
    rules = shipped()
    (live_role,) = rules["live"]
    named = {x for to in escalations(rules).values() for x in to} | {live_role}
    (feed_role,) = named - {live_role}
    return live_role, feed_role


class P302RulesFileShape(unittest.TestCase):
    def test_p3_02_every_rung_has_all_six_fields(self):
        rungs = shipped()["rungs"]
        self.assertEqual(len(rungs), 17)
        for n, row in enumerate(rungs):
            with self.subTest(row=n):
                self.assertEqual(set(row), FIELDS)

    def test_p3_02_the_file_names_stages_0_2_3_4_5_and_no_other(self):
        rungs = shipped()["rungs"]
        self.assertEqual({r["stage"] for r in rungs}, {0, 2, 3, 4, 5})
        self.assertEqual(set(shipped()["clocks"]), {"0", "2", "3", "4", "5"})
        self.assertEqual({r["hour"] for r in rungs if r["stage"] == 0}, {0, 2, 4})      # stage 0: Active Sprint rows only, hours 0, 2, 4

    def test_p3_02_the_rungs_of_each_stage_are_the_hours_the_design_names(self):
        hours = {}
        for r in shipped()["rungs"]:
            hours.setdefault(r["stage"], []).append(json.dumps(r["hour"], sort_keys=True))
        self.assertEqual(hours, {0: ["0", "2", "4"], 2: ["0", "2", "4", '{"every": 2, "from": 6}', "8"], 3: ["0", "1", "2", "4"], 4: ["0", "2", "4"],
                                 5: ["0", '{"every": 1, "from": 1}']})


class P302Rungs(Case):
    def sprint(self, ticket="1702"):
        self.put(ticket, "TICKET_CREATED", T0, 0, active_sprint=True)

    def test_p3_02_stage_0_hours_0_and_2_do_ready_work_and_say_nothing_else_hours_1_and_3_wait(self):
        self.sprint()
        for hour in (0, 2):
            out = self.run_sweep(hour)
            self.assertEqual(self.kinds(out), ["HOURLY_TICK"])
            self.assertEqual((out[0]["event"]["act"], out[0]["event"]["verify"], out[0]["event"]["hour"]), ("ready_work", "always", hour))
            self.assertNotIn("gathered", out[0]["event"])
        for hour in (1, 3):
            self.assertEqual([e["event"]["act"] for e in self.run_sweep(hour)], ["waiting"])

    def test_p3_02_stage_0_hour_4_tells_the_feed_role_only_and_a_ticket_not_in_the_active_sprint_gets_nothing(self):
        self.sprint()
        self.put("1703", "TICKET_CREATED", T0, 0)
        for hour in (0, 2):
            self.run_sweep(hour)
        out = self.run_sweep(4)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "ESCALATED"])
        self.assertEqual({e["ticket"] for e in out}, {"1702"})
        esc = out[-1]["event"]
        live_role, feed_role = roles()
        self.assertEqual((esc["to"], esc["live"]), ([feed_role], []))                  # the retro feed only: the live role is not told live

    def test_p3_02_build_hour_6_with_no_movement_stops_the_build_and_hour_8_stops_hard_even_when_moving(self):
        self.build()
        self.run_sweep(0)
        for hour, n in ((2, 1), (4, 2)):
            self.measures[("1800", "build_progress")]["tests_passing"] = n
            self.assertNotIn("BUILD_STOPPED", self.kinds(self.run_sweep(hour)))        # moving: kept open
        out = self.run_sweep(6)                                                       # no rise since hour 4
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_STOPPED", "ESCALATED"])
        stop = out[2]["event"]
        self.assertEqual((stop["stop"], out[2]["result"]), ("first", "fail"))
        live_role, feed_role = roles()
        self.assertEqual(out[3]["event"]["to"], [live_role, feed_role])
        later = self.run_sweep(8)                                                     # the stop ended the clock: no rung, no second stop, only "waiting"
        self.assertEqual(([e["event"]["kind"] for e in later], later[0]["event"]["act"]), (["HOURLY_TICK"], "waiting"))

    def test_p3_02_build_hour_8_is_a_hard_stop_with_the_stop_marked_hard_8h(self):
        self.build()
        self.run_sweep(0)
        for hour, n in ((2, 1), (4, 2), (6, 3)):
            self.measures[("1800", "build_progress")]["tests_passing"] = n
            self.run_sweep(hour)
        self.measures[("1800", "build_progress")]["tests_passing"] = 4
        out = self.run_sweep(8)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_STOPPED", "ESCALATED"])
        self.assertEqual((out[0]["event"]["act"], out[0]["event"]["verify"]), ("hard_stop", "never"))
        self.assertEqual(out[2]["event"]["stop"], "hard_8h")
        live_role, feed_role = roles()
        self.assertEqual(out[3]["event"]["to"], [live_role, feed_role])


class P305WhoIsTold(Case):
    def test_p3_05_the_rules_file_tells_the_live_role_live_and_only_where_a_rung_names_it(self):
        rules = shipped()
        live_role, feed_role = roles()
        self.assertEqual(rules["live"], [live_role])
        self.assertNotEqual(live_role, feed_role)
        got = escalations(rules)
        everyone = {x for to in got.values() for x in to}
        self.assertEqual(everyone | {live_role}, {live_role, feed_role})                 # exactly two distinct roles in the file
        feed_only = {k for k, v in got.items() if v == [feed_role]}
        both_roles = {k for k, v in got.items() if v == [live_role, feed_role]}
        self.assertEqual(feed_only, {(0, "4", "fail"), (5, "0", "fail")})                # Backlog +4 and the done-check at merge: the retro feed
        self.assertEqual(both_roles, {(2, "4", "pass"), (2, "4", "fail"), (2, '{"every": 2, "from": 6}', "fail"), (2, "8", "fail"), (3, "4", "fail"), (4, "4", "fail"),
                                      (5, '{"every": 1, "from": 1}', "fail")})
        self.assertEqual(set(got), feed_only | both_roles)                               # no other rung escalates
        self.assertEqual(len(got), 9)                                                    # and no live-only list exists

    def test_p3_05_build_hour_4_still_moving_tells_the_live_role_live_and_the_feed_role_by_the_feed(self):
        self.build()
        self.run_sweep(0)
        self.measures[("1800", "build_progress")]["tests_passing"] = 1
        self.run_sweep(2)
        self.measures[("1800", "build_progress")]["tests_passing"] = 2
        out = self.run_sweep(4)                                                       # moving but not done: kept open, still told
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "ESCALATED"])
        live_role, feed_role = roles()
        self.assertEqual((out[-1]["event"]["to"], out[-1]["event"]["live"]), ([live_role, feed_role], [live_role]))

    def test_p3_05_build_hour_4_stopped_tells_the_live_role_live_and_the_feed_role_by_the_feed(self):
        self.build()
        for hour in (0, 2):
            self.run_sweep(hour)
        out = self.run_sweep(4)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_STOPPED", "ESCALATED"])
        live_role, feed_role = roles()
        self.assertEqual((out[-1]["event"]["to"], out[-1]["event"]["live"]), ([live_role, feed_role], [live_role]))

    def test_p3_05_backlog_hour_4_goes_to_the_retro_feed_only_never_live(self):
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        out = self.run_sweep(4)
        esc = [e for e in out if e["event"]["kind"] == "ESCALATED"][0]["event"]
        live_role, feed_role = roles()
        self.assertEqual((esc["to"], esc["live"]), ([feed_role], []))

    def test_p3_05_the_feed_is_cut_at_0400_dubai_a_day_before_the_0500_retro(self):
        dubai = datetime.timezone(datetime.timedelta(hours=4))
        for ts in (T0, T0 + 5 * H, T0 + 17 * H):
            cut = self.sweep.feed_cut(ts)
            d = datetime.datetime.fromtimestamp(cut, dubai)
            self.assertEqual((d.hour, d.minute, d.second), (4, 0, 0))
            self.assertTrue(ts < cut <= ts + 24 * H)
        d = datetime.datetime(2026, 11, 28, 3, 59, 59, tzinfo=dubai)
        self.assertEqual(datetime.datetime.fromtimestamp(self.sweep.feed_cut(int(d.timestamp())), dubai).day, 28)       # before 04:00: this morning's cut
        d = datetime.datetime(2026, 11, 28, 4, 0, 0, tzinfo=dubai)
        self.assertEqual(datetime.datetime.fromtimestamp(self.sweep.feed_cut(int(d.timestamp())), dubai).day, 29)       # at 04:00: the cut has made its feed, the next is tomorrow's
        doc = self.sweep.feed_cut.__doc__
        self.assertIn("04:00", doc)
        self.assertIn("retro is at 05:00", doc)                                          # the retro itself is the feed role's, an hour after the cut; the code holds no 05:00 time

    def test_p3_05_an_escalation_after_the_0400_cut_is_in_the_next_feed_and_not_in_that_day(self):
        cut = self.sweep.feed_cut(T0)
        live_role, feed_role = roles()
        self.put("1900", "ESCALATED", cut - 60, to=[feed_role], why="before the cut")
        self.put("1901", "ESCALATED", cut + 60, to=[feed_role], why="between 04:00 and the 05:00 retro: tomorrow's feed")
        out = str(Path(self.dir.name) / "f.jsonl")
        self.assertEqual(self.sweep.retro_feed(self.path, cut, out), 1)
        self.assertEqual(json.loads(Path(out).read_text(encoding="utf-8"))["ticket"], "1900")
        self.assertEqual(self.sweep.retro_feed(self.path, cut + 24 * H, out), 1)
        self.assertEqual(json.loads(Path(out).read_text(encoding="utf-8"))["ticket"], "1901")

    def test_p3_05_the_feed_day_holds_the_first_second_after_its_start_and_not_the_cut_itself(self):
        cut = self.sweep.feed_cut(T0)
        day = 24 * H
        _, feed_role = roles()
        for ticket, ts in (("1910", cut - day - 1), ("1911", cut - day), ("1912", cut - 1), ("1913", cut)):
            self.put(ticket, "ESCALATED", ts, to=[feed_role], why="feed day edge")
        out = str(Path(self.dir.name) / "f.jsonl")

        def tickets(at):
            self.sweep.retro_feed(self.path, at, out)
            return [json.loads(x)["ticket"] for x in Path(out).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(tickets(cut), ["1911", "1912"])            # exactly cut - 24h is in, one second before it is out, exactly the cut is out
        self.assertEqual(tickets(cut + day), ["1913"])              # exactly the cut is in the next feed


if __name__ == "__main__":
    unittest.main()
