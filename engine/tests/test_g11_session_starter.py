"""G11 C16 (row 1911): the build-session starter. Every effect (load read, spawn, ledger write, notifier) is a fake function here: no session, no process, no message is ever made."""
import unittest

from bifrost import session_starter as ss


class Fx:
    def __init__(self, load=1.0, cores=4, fail=False):
        self.load, self.cores, self.fail = load, cores, fail
        self.spawned, self.rows, self.escalations = [], [], []

    def read_load(self):
        if isinstance(self.load, Exception):
            raise self.load
        return self.load

    def read_cores(self):
        return self.cores

    def spawn(self, spec):
        if self.fail:
            raise RuntimeError("box refused")
        self.spawned.append(spec)
        return "s-" + spec["ticket"]

    def record(self, ticket, kind, detail):
        self.rows.append((ticket, kind))

    def escalate(self, ticket, text):
        self.escalations.append((ticket, text))

    def run(self, events, live=True):
        return ss.sweep(events, read_load=self.read_load, read_cores=self.read_cores, spawn=self.spawn, record=self.record, escalate=self.escalate, live=live, has_session=lambda t: False, escalated=set(), day="2026-12-01")


ENTER = {"ticket": "1911", "from": 1, "to": 2, "owner": "box-a"}


class Starter(unittest.TestCase):
    def test_a_ticket_entering_build_starts_a_session_with_no_message_from_a_person(self):
        f = Fx()
        rep = f.run([ENTER, {"ticket": "1912", "from": 2, "to": 3, "owner": "box-a"}])
        self.assertEqual(len(f.spawned), 1)
        self.assertEqual(f.spawned[0]["ticket"], "1911")
        self.assertEqual(f.spawned[0]["box"], "box-a")
        self.assertEqual(f.spawned[0]["person_messages"], 0)
        self.assertEqual(rep["starts"], 1)

    def test_the_load_gate_is_respected(self):
        f = Fx(load=4.4, cores=4)          # 110%
        rep = f.run([ENTER])
        self.assertEqual((f.spawned, rep["starts"]), ([], 0))
        f = Fx(load=4.0, cores=4)          # exactly 100% is not over
        self.assertEqual(f.run([ENTER])["starts"], 1)
        f = Fx(load=RuntimeError("no file"))
        rep = f.run([ENTER])
        self.assertEqual((f.spawned, rep["starts"]), ([], 0))
        self.assertEqual(rep["not_checked"], [{"ticket": "1911", "why": "NOT CHECKED: load could not be read, no start"}])
        f = Fx(cores=0)
        self.assertEqual(f.run([ENTER])["starts"], 0)

    def test_start_status_and_stop_are_recorded_on_the_ledger_row(self):
        f = Fx()
        f.run([ENTER])
        ss.status("1911", "s-1911", "running", record=f.record)
        ss.stop("1911", "s-1911", record=f.record)
        self.assertEqual([k for t, k in f.rows if t == "1911"], ["start", "status", "stop"])

    def test_a_failed_start_raises_a_notifier_escalation(self):
        f = Fx(fail=True)
        rep = f.run([ENTER])
        self.assertEqual(rep["starts"], 0)
        self.assertEqual(len(f.escalations), 1)
        self.assertEqual(f.escalations[0][0], "1911")
        self.assertNotIn(("1911", "start"), f.rows)

    def test_stop_is_recorded_on_the_ledger_row(self):
        f = Fx()
        ss.stop("1911", "s-1911", record=f.record)
        self.assertEqual(f.rows, [("1911", "stop")])

    def test_dry_default_spawns_nothing_and_lists_what_it_would_start(self):
        f = Fx()
        rep = ss.sweep([ENTER], read_load=f.read_load, read_cores=f.read_cores)
        self.assertEqual((f.spawned, f.rows, rep["starts"]), ([], [], 0))
        self.assertEqual([i["ticket"] for i in rep["items"]], ["1911"])
        self.assertTrue(rep["shadow"])
        with self.assertRaises(ss.StarterError):
            ss.sweep([ENTER], read_load=f.read_load, read_cores=f.read_cores, live=True)


def _kw(f, **more):
    d = dict(read_load=f.read_load, read_cores=f.read_cores, spawn=f.spawn, record=f.record, escalate=f.escalate, live=True, has_session=lambda t: False, escalated=set(), day="2026-12-01")
    d.update(more)
    return d


class Gaps(unittest.TestCase):
    def test_stage_is_read_by_the_engine_helpers_in_both_numberings(self):
        for mark in ({}, {"stage_numbering": 1}, {"stage_numbering": 2}):
            f = Fx()
            ev = {"ticket": "1", "owner": "b", "prev": dict({"stage": 1}, **mark), "row": dict({"stage": 2}, **mark)}
            self.assertEqual(ss.sweep([ev], **_kw(f))["starts"], 1 if mark.get("stage_numbering") == 2 else 0, mark)      # the old numbers are refused (row 1878 step 6b): no start
            f = Fx()
            same = {"ticket": "1", "owner": "b", "prev": dict({"stage": 2}, **mark), "row": dict({"stage": 2}, **mark)}
            self.assertEqual(ss.sweep([same], **_kw(f))["starts"], 0, mark)
            f = Fx()
            other = {"ticket": "1", "owner": "b", "prev": dict({"stage": 1}, **mark), "row": dict({"stage": 3}, **mark)}
            self.assertEqual(ss.sweep([other], **_kw(f))["starts"], 0, mark)
        f = Fx()
        bad = {"ticket": "1", "owner": "b", "prev": {"stage": 1}, "row": {"stage": 2, "stage_numbering": 3}}
        rep = ss.sweep([bad], **_kw(f))
        self.assertEqual(rep["starts"], 0)
        self.assertIn("NOT CHECKED", rep["not_checked"][0]["why"])

    def test_the_same_entry_on_a_second_sweep_starts_nothing(self):
        f = Fx()
        live = set()
        kw = _kw(f, has_session=lambda t: t in live)
        self.assertEqual(ss.sweep([ENTER], **kw)["starts"], 1)
        live.add("1911")
        self.assertEqual(ss.sweep([ENTER], **kw)["starts"], 0)
        self.assertEqual(len(f.spawned), 1)

    def test_a_sweep_is_capped_and_the_rest_are_listed(self):
        f = Fx()
        evs = [{"ticket": str(i), "from": 1, "to": 2, "owner": "o%d" % (i % 50)} for i in range(1000)]
        rep = ss.sweep(evs, **_kw(f))
        self.assertEqual(rep["starts"], ss.MAX_STARTS)
        self.assertEqual(len(f.spawned), ss.MAX_STARTS)
        capped = [n for n in rep["not_checked"] if n["why"] == ss.CAP_TEXT]
        self.assertEqual(len(capped), 1000 - ss.MAX_STARTS)
        f = Fx()
        rep = ss.sweep(evs[:200], **_kw(f, max_starts=7, per_owner=1))
        self.assertEqual(rep["starts"], 7)
        f = Fx()
        same_owner = [{"ticket": str(i), "from": 1, "to": 2, "owner": "o"} for i in range(10)]
        self.assertEqual(ss.sweep(same_owner, **_kw(f, max_starts=9, per_owner=2))["starts"], 2)

    def test_a_raising_record_or_escalate_does_not_stop_the_sweep(self):
        f = Fx()
        def bad_record(t, k, d):
            raise OSError("ledger down")
        evs = [{"ticket": str(i), "from": 1, "to": 2, "owner": "o%d" % i} for i in range(3)]
        rep = ss.sweep(evs, **_kw(f, record=bad_record))
        self.assertEqual(len(f.spawned), 3)
        self.assertEqual(len([n for n in rep["not_checked"] if "NOT CHECKED" in n["why"]]), 3)
        f = Fx(fail=True)
        def bad_escalate(t, x):
            raise OSError("notifier down")
        rep = ss.sweep(evs, **_kw(f, escalate=bad_escalate))
        self.assertEqual(rep["starts"], 0)
        self.assertEqual(len(rep["not_checked"]), 3)

    def test_a_persistent_failure_escalates_once_per_ticket_per_day_without_newlines(self):
        f = Fx(fail=True)
        seen = set()
        kw = _kw(f, escalated=seen, day="2026-12-01")
        ss.sweep([ENTER], **kw)
        ss.sweep([ENTER], **kw)
        self.assertEqual(len(f.escalations), 1)
        ss.sweep([ENTER], **dict(kw, day="2026-12-02"))
        self.assertEqual(len(f.escalations), 2)
        f2 = Fx()
        def multi(spec):
            raise RuntimeError("a\nb\r\nc")
        ss.sweep([ENTER], **_kw(f2, spawn=multi))
        self.assertNotIn("\n", f2.escalations[0][1])
        self.assertNotIn("\r", f2.escalations[0][1])


class LiveNeeds(unittest.TestCase):
    def test_live_without_has_session_is_refused(self):
        f = Fx()
        kw = _kw(f)
        del kw["has_session"]
        with self.assertRaises(ss.StarterError):
            ss.sweep([ENTER], **kw)
        self.assertEqual(f.spawned, [])

    def test_live_without_the_escalated_set_is_refused(self):
        f = Fx()
        kw = _kw(f)
        del kw["escalated"]
        with self.assertRaises(ss.StarterError):
            ss.sweep([ENTER], **kw)
        self.assertEqual(f.spawned, [])


class Malformed(unittest.TestCase):
    def test_events_that_are_not_a_list_start_nothing_and_say_so(self):
        for bad in (None, 5, "abc", {"ticket": "1"}, ("x",)):
            f = Fx()
            rep = ss.sweep(bad, **_kw(f, day="d"))
            self.assertEqual((rep["starts"], f.spawned), (0, []), bad)
            self.assertEqual(len(rep["not_checked"]), 1, bad)
            self.assertIn("NOT CHECKED", rep["not_checked"][0]["why"], bad)

    def test_a_bad_entry_or_ticket_is_listed_and_the_others_still_run(self):
        f = Fx()
        evs = [None, 7, {"ticket": ["x"], "from": 1, "to": 2, "owner": "o"}, {"ticket": {"a": 1}, "from": 1, "to": 2, "owner": "o"}, {"ticket": "", "from": 1, "to": 2, "owner": "o"}, ENTER]
        rep = ss.sweep(evs, **_kw(f, day="d"))
        self.assertEqual(rep["starts"], 1)
        self.assertEqual(len(rep["not_checked"]), 5)

    def test_bad_caps_are_refused(self):
        for bad in (True, False, 1.5, 2.0, "3", None, -1):
            for name in ("max_starts", "per_owner"):
                f = Fx()
                with self.assertRaises(ss.StarterError, msg=(name, bad)):
                    ss.sweep([ENTER], **_kw(f, day="d", **{name: bad}))
                self.assertEqual(f.spawned, [])
        f = Fx()
        self.assertEqual(ss.sweep([ENTER], **_kw(f, day="d", max_starts=0))["starts"], 0)
        self.assertEqual(len(f.spawned), 0)
        f = Fx()
        self.assertEqual(ss.sweep([ENTER], **_kw(f, day="d", per_owner=0))["starts"], 0)

    def test_an_empty_or_non_text_day_sends_no_escalation(self):
        for day in ("", " ", None, 5):
            f = Fx(fail=True)
            esc = set()
            rep = ss.sweep([ENTER], **_kw(f, escalated=esc, day=day))
            self.assertEqual(f.escalations, [], day)
            self.assertEqual(esc, set(), day)
            self.assertTrue(any("NOT CHECKED" in n["why"] for n in rep["not_checked"]), day)

    def test_an_escalation_that_raised_is_tried_again_next_sweep(self):
        f = Fx(fail=True)
        calls = []
        def flaky(t, x):
            calls.append(t)
            if len(calls) == 1:
                raise OSError("down")
            f.escalations.append((t, x))
        esc = set()
        kw = _kw(f, escalate=flaky, escalated=esc, day="d")
        ss.sweep([ENTER], **kw)
        self.assertEqual(esc, set())
        ss.sweep([ENTER], **kw)
        self.assertEqual(len(f.escalations), 1)
        self.assertEqual(esc, {("1911", "d")})
        ss.sweep([ENTER], **kw)
        self.assertEqual(len(f.escalations), 1)

    def test_a_spawn_without_a_session_id_is_a_failure_not_a_start(self):
        for ret in (None, 5, "", "  "):
            f = Fx()
            rep = ss.sweep([ENTER], **_kw(f, spawn=lambda spec, r=ret: r, day="d"))
            self.assertEqual((rep["starts"], rep["started"]), (0, []), ret)
            self.assertEqual(f.rows, [], ret)
            self.assertEqual(len(f.escalations), 1, ret)


class Repro(unittest.TestCase):
    def test_an_unhashable_ticket_in_dry_mode_is_listed_and_does_not_abort(self):
        rep = ss.sweep([{"ticket": ["a"], "from": 1, "to": 2, "owner": "b"}, ENTER], read_load=lambda: 1, read_cores=lambda: 4)
        self.assertEqual(len(rep["not_checked"]), 1)
        self.assertEqual(rep["not_checked"][0]["why"], "NOT CHECKED: a Build entry has no ticket id, no start")
        self.assertEqual([i["ticket"] for i in rep["items"]], ["1911"])
        rep = ss.sweep([{"ticket": ["a"], "from": 1, "to": 2, "owner": "b"}], read_load=lambda: 1, read_cores=lambda: 4)
        self.assertEqual((rep["items"], len(rep["not_checked"])), ([], 1))

    def test_a_list_day_in_the_failing_spawn_path_sends_no_escalation(self):
        f = Fx(fail=True)
        rep = ss.sweep([ENTER], **_kw(f, day=["x"]))
        self.assertEqual(f.escalations, [])
        self.assertTrue(any("NOT CHECKED" in n["why"] for n in rep["not_checked"]))


class Huge(unittest.TestCase):
    def test_a_huge_load_or_core_count_is_not_checked_and_the_sweep_survives(self):
        for load, cores in ((10 ** 400, 4), (-10 ** 400, 4), (1.0, 10 ** 400), (10 ** 400, 10 ** 400)):
            for live in (False, True):
                f = Fx(load=load, cores=cores)
                kw = _kw(f, live=live)
                rep = ss.sweep([ENTER], **kw)
                self.assertEqual((rep["starts"], f.spawned, rep["items"]), (0, [], []), (load, cores, live))
                self.assertEqual(rep["not_checked"], [{"ticket": "1911", "why": "NOT CHECKED: load could not be read, no start"}], (load, cores, live))


if __name__ == "__main__":
    unittest.main()
