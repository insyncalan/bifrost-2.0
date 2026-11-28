"""P9b-06: the known-reasons table (engine/rules/known_reasons.json). One reviewed file of known causes gives `known` to compare_hour and `causes` to board_vs_ledger,
every entry with an expiry. Fixtures and temp files only: no network, no real ledger.
Run: cd engine && python3 -m unittest tests.test_p9b_known_reasons"""
import copy
import datetime
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from bifrost import drift, dume, drift_job, hourly

try:
    from bifrost import known_reasons
except ImportError:      # red on main: every test fails on its own
    known_reasons = None
from tests.test_p9b_drift_job import Transport, env
from tests.test_p9b_hourly import T0, Http

HOUR = 3600
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
TODAY = datetime.datetime.fromtimestamp(T0, DUBAI).date()      # 2026-11-18 Dubai


def day(n):
    return (TODAY + datetime.timedelta(days=n)).isoformat()


def midnight(date):
    return datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp()


def entry(**kw):
    e = {"id": "kr-1", "cause": "keeper_gap_duty_5", "scope": "shadow", "tickets": ["1712"], "reason": "Keeper gap, duty 5", "proof": "2201", "added": day(-1), "expires": day(5)}
    e.update(kw)
    return {k: v for k, v in e.items() if v is not None}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p9b-kr-")
        self.addCleanup(self.dir.cleanup)
        self.log = os.path.join(self.dir.name, "drift.jsonl")

    def table(self, *entries, name="kr.json"):
        p = os.path.join(self.dir.name, name)
        with open(p, "w") as f:
            json.dump({"entries": list(entries)}, f)
        return p

    def lines(self, path=None):
        path = path or self.log
        return [json.loads(x) for x in open(path, encoding="utf-8")] if os.path.exists(path) else []


class Table(Base):
    def test_1_a_valid_entry_gives_known_for_its_ticket_with_reason_and_compare_hour_logs_explained_true(self):
        got = known_reasons.load(self.table(entry()), now=T0)
        self.assertTrue(got["ok"])
        self.assertEqual((got["shadow"], got["board"], got["expired"]), ({"1712": "Keeper gap, duty 5"}, {}, []))
        drift_job.compare_hour({}, {"1712": "3"}, self.log, T0, known=got["shadow"])
        self.assertEqual([(l["ticket"], l["explained"], l["reason"]) for l in self.lines()], [("1712", True, "Keeper gap, duty 5")])

    def test_2_a_missing_or_unreadable_file_is_ok_false_not_checked_and_never_a_clean_hour(self):
        bad = os.path.join(self.dir.name, "bad.json")
        open(bad, "w").write("{nope")
        for p in (os.path.join(self.dir.name, "none.json"), bad):
            self.assertEqual(known_reasons.load(p, now=T0), {"shadow": {}, "board": {}, "expired": [], "ok": False})
        argv = ["--ledger", os.path.join(self.dir.name, "l.db"), "--drift-log", self.log, "--shadow", os.path.join(self.dir.name, "s.jsonl"),
                "--state", os.path.join(self.dir.name, "st.json"), "--known-reasons", bad]
        self.assertEqual(hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0), 0)
        self.assertTrue(any(l.get("line", "").startswith("NOT CHECKED: known reasons") for l in self.lines()))

    def test_3_a_bad_entry_refuses_the_whole_file(self):
        bads = [entry(cause=None), entry(cause="weather"), entry(tickets=None), entry(tickets=[]), entry(tickets=["*"]), entry(tickets=["17*"]), entry(proof=None), entry(proof=""),
                entry(added="18-11-2026"), entry(expires="soon"), entry(scope="all"), entry(reason=""), entry(id=None),
                entry(added=day(0), expires=day(-1)), entry(added=day(0), expires=day(0)),
                entry(added=day(0), expires=day(known_reasons.MAX_LIFE_DAYS + 1))]
        for bad in bads:
            got = known_reasons.load(self.table(entry(id="good", tickets=["5"]), bad), now=T0)
            self.assertEqual(got, {"shadow": {}, "board": {}, "expired": [], "ok": False}, bad)
        ok = known_reasons.load(self.table(entry(added=day(0), expires=day(known_reasons.MAX_LIFE_DAYS))), now=T0)
        self.assertTrue(ok["ok"])      # exactly MAX_LIFE_DAYS is allowed
        self.assertFalse(known_reasons.load(self.table(entry(), entry()), now=T0)["ok"])      # a repeated id

    def test_4_an_entry_at_or_after_its_expiry_date_gives_no_reason_and_the_diff_is_unexplained_again(self):
        p = self.table(entry(expires=day(0)))
        for now in (midnight(day(0)), midnight(day(0)) + 5 * HOUR, midnight(day(3))):
            got = known_reasons.load(p, now=now)
            self.assertEqual((got["ok"], got["shadow"], got["expired"]), (True, {}, ["kr-1"]))
        drift_job.compare_hour({}, {"1712": "3"}, self.log, midnight(day(0)), known=got["shadow"])
        self.assertEqual([(l["explained"], l["reason"]) for l in self.lines()], [(False, "unexplained")])

    def test_5_an_expired_entry_logs_one_line_per_dubai_day_naming_its_id_and_not_one_per_hour(self):
        p = self.table(entry(expires=day(0)))
        t = midnight(day(0))
        for h in (0, 1, 7, 22):
            known_reasons.for_hour(p, self.log, t + h * HOUR)
        one = self.lines()
        self.assertEqual(len(one), 1)
        self.assertIn("known reason kr-1 expired " + day(0), one[0]["line"])
        self.assertEqual(one[0]["hour"], int(t) // HOUR)
        known_reasons.for_hour(p, self.log, t + 24 * HOUR + HOUR)      # the next Dubai day: one more line
        self.assertEqual(len(self.lines()), 2)
        self.assertEqual(len({l["key"] for l in self.lines()}), 2)

    def test_6_expiry_is_00_00_dubai_of_the_date_to_the_second(self):
        p = self.table(entry(expires=day(2)))
        m = midnight(day(2))
        self.assertEqual(known_reasons.load(p, now=m - 1)["shadow"], {"1712": "Keeper gap, duty 5"})
        self.assertEqual(known_reasons.load(p, now=m - 1)["expired"], [])
        self.assertEqual(known_reasons.load(p, now=m)["shadow"], {})
        self.assertEqual(known_reasons.load(p, now=m)["expired"], ["kr-1"])

    def test_8_an_entry_covers_only_the_tickets_it_names(self):
        got = known_reasons.load(self.table(entry(tickets=["1", "2"])), now=T0)
        self.assertEqual(sorted(got["shadow"]), ["1", "2"])
        drift_job.compare_hour({}, {"1": "3", "2": "3", "3": "3"}, self.log, T0, known=got["shadow"])
        self.assertEqual({l["ticket"]: l["explained"] for l in self.lines()}, {"1": True, "2": True, "3": False})

    def test_10_a_shadow_scoped_entry_does_not_become_a_board_cause_and_the_reverse(self):
        got = known_reasons.load(self.table(entry(id="a", tickets=["1"]), entry(id="b", scope="board", tickets=["2"], cause="github_lag", reason="lag")), now=T0)
        self.assertEqual((got["shadow"], got["board"]), ({"1": "Keeper gap, duty 5"}, {"2": "lag"}))

    def test_13_the_alias_map_is_not_in_the_table_and_an_alias_entry_is_refused(self):
        self.assertFalse(any(hasattr(known_reasons, n) for n in ("ALIAS_REASON", "OLD_0_4_ALIAS", "old_status_alias")))
        self.assertFalse(known_reasons.load(self.table(entry(cause="alias")), now=T0)["ok"])
        self.assertFalse(known_reasons.load(self.table(entry(cause="old_status_alias")), now=T0)["ok"])

    def test_14_the_shipped_engine_rules_known_reasons_json_loads_ok_and_has_no_expired_entry_at_the_build_date(self):
        got = known_reasons.load(now=time.time())
        self.assertTrue(got["ok"])
        self.assertEqual(got["expired"], [])
        self.assertTrue(os.path.isfile(known_reasons.RULES))


class Wiring(Base):
    def setUp(self):
        super().setUp()
        self.gw = dume.Gateway(os.path.join(self.dir.name, "l.db"), now=lambda: T0, alert=lambda a: None)
        self.addCleanup(self.gw.close)
        self.gw.append(env("1712", 1, "TICKET_CREATED", 0))
        self.gw.append(env("1712", 2, "BRANCH_CREATED", 2))
        self.out = []

    def test_9_a_board_scoped_entry_gives_board_vs_ledger_an_explained_not_on_board_line_and_the_fix_order_is_still_emitted(self):
        got = known_reasons.load(self.table(entry(scope="board", cause="github_lag", reason="lag", tickets=["1712"])), now=T0)
        drift_job.run_hour(Transport({}, []), self.gw, self.log, T0, self.out.append, causes=got["board"])
        nb = [l for l in self.lines() if l.get("kind") == "not_on_board"]
        self.assertEqual([(l["ticket"], l["explained"], l["reason"]) for l in nb], [("1712", True, "not on board: lag")])
        direct = drift.board_vs_ledger({}, drift_job.ledger_rows(self.gw), T0, causes=got["board"])      # the order is still made (run_hour hands on none for a card with no row: its log key differs, drift_job_exact)
        self.assertEqual([(o["ticket"], o["value"]) for o in direct["fixes"]], [("1712", "2 Build")])

    def test_11_run_hour_with_no_table_is_byte_for_byte_the_present_log(self):
        outs = []
        for kw in ({}, {"causes": None}, {"causes": {}}):
            log = os.path.join(self.dir.name, "d%d.jsonl" % len(outs))
            out = []
            drift_job.run_hour(Transport({"1712": {"status": "1 Ready for Build", "release": None}, "9": {"status": "3 Build", "release": None}}, []), self.gw, log, T0, out.append, **kw)
            outs.append((open(log).read(), json.dumps(out, sort_keys=True)))
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(outs[0], outs[2])
        for kw in ({}, {"known": None}, {"known": {}}):
            log = os.path.join(self.dir.name, "c%d.jsonl" % len(outs))
            drift_job.compare_hour({"1": "3"}, {"1": "4"}, log, T0, **kw)
            outs.append(open(log).read())
        self.assertEqual(outs[3:], [outs[3]] * 3)

    def test_7_keeper_known_wins_over_a_table_entry_for_the_same_ticket(self):
        h = HourlyRun(self)
        h.run(rows=[{"row": 5, "stage": 8, "release": "none", "gh": {"issue_state": "closed", "pr_state": None, "tag": None}}],
              entries=[entry(tickets=["5", "6"], reason="from the table")])
        known = h.compare.call_args.kwargs["known"]
        self.assertEqual(known["5"], hourly.CLOSED_REASON)
        self.assertEqual(known["6"], "from the table")

    def test_12_hourly_main_reads_the_file_once_per_run_and_passes_both_maps(self):
        h = HourlyRun(self)
        h.run(rows=None, entries=[entry(tickets=["6"], reason="s"), entry(id="kr-2", scope="board", cause="github_lag", tickets=["7"], reason="b")])
        self.assertEqual(h.load.call_count, 1)
        self.assertEqual(h.compare.call_args.kwargs["known"], {"6": "s"})
        self.assertEqual(h.run_hour.call_args.kwargs["causes"], {"7": "b"})


class HourlyRun:
    """Runs hourly.main with spies on load, run_hour and compare_hour (each calls through)."""
    def __init__(self, t):
        self.t = t

    def run(self, rows, entries):
        t, d = self.t, self.t.dir.name
        argv = ["--ledger", os.path.join(d, "l2.db"), "--drift-log", os.path.join(d, "dr.jsonl"), "--shadow", os.path.join(d, "s.jsonl"), "--state", os.path.join(d, "st.json"),
                "--known-reasons", t.table(*entries, name="kr2.json")]
        if rows is not None:
            kf = os.path.join(d, "keeper.json")
            json.dump({"at": T0, "names": ["a"] * 8, "stage0_name": "x", "rows": [dict({"owner": "", "hold": "", "pr": None, "title": "t", "src": "release.json", "ts": 1}, **r) for r in rows]}, open(kf, "w"))
            os.utime(kf, (T0 - 60, T0 - 60))
            argv += ["--keeper-rows", kf]
        with mock.patch.object(known_reasons, "load", wraps=known_reasons.load) as self.load, mock.patch.object(drift_job, "run_hour", wraps=drift_job.run_hour) as self.run_hour, \
                mock.patch.object(drift_job, "compare_hour", wraps=drift_job.compare_hour) as self.compare:
            code = hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0)
        t.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
