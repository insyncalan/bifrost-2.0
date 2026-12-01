"""P4 (row 1819, plan C8): the merge driver. Pure, shadow first: MERGE_QUEUED + the queue label for a QA_PASSED ticket, MERGE_FAILED to rework, the halving fed by the real combined result. Ledger envelopes (ruling 30-11 15:47)."""
import ast
import inspect
import unittest

from bifrost import ledger, merge_driver as m

H = "a" * 40
H2 = "b" * 40
TS = 1796000000


def facts(ticket="1819", pr=77, head=H, stage="QA_PASSED", **more):
    d = {"ticket": ticket, "pr": pr, "head": head, "stage": stage, "ts": TS, "read": {"sha8": head[:8] if isinstance(head, str) else None, "verdict": "APPROVE"}, "ci": "success", "hold": None}
    d.update(more)
    return d


def table(d):
    return lambda t: d.get(t)


class Rec:
    def __init__(self, boom=()):
        self.calls, self.boom = [], set(boom)

    def write(self, env):
        if env["ticket"] in self.boom:
            raise RuntimeError("ledger down")
        self.calls.append(("write", env))

    def label(self, pr, name):
        self.calls.append(("label", pr, name))


class MergeQueued(unittest.TestCase):
    def test_nothing_is_written_unless_live_is_exactly_true_and_a_raise_is_listed(self):
        f = table({"1": facts("1", 11), "2": facts("2", 12), "3": facts("3", 13), "4": facts("4", 14, stage="3"), "5": None})
        for live in (False, None, "true", 1, "yes", 0):
            r = Rec()
            rep = m.drive_merge(["1", "2"], f, live=live, write=r.write, label=r.label)
            self.assertEqual((r.calls, rep["shadow"], rep["written"]), ([], True, []), live)
        with self.assertRaises(m.DriverError):
            m.drive_merge(["1"], f, live=True)
        r = Rec(boom=["2"])
        rep = m.drive_merge(["1", "2", "3", "4", "5"], f, live=True, write=r.write, label=r.label)
        self.assertFalse(rep["shadow"])
        self.assertEqual(rep["written"], ["1", "3"])
        nc = {x["ticket"] for x in rep["not_checked"]}
        self.assertEqual(nc, {"2", "4", "5"})
        self.assertEqual([c[1]["ticket"] for c in r.calls if c[0] == "write"], ["1", "3"])


class TicketField(unittest.TestCase):
    def test_the_ticket_field_wins_over_the_branch_and_no_field_is_not_checked(self):
        f = table({"x": facts("1819", 5, branch="team-x-1111-foo", title="Row 1111: other (#5)"), "y": {"pr": 6, "head": H, "stage": "QA_PASSED", "ts": TS, "branch": "team-x-1111-foo"}})
        r = Rec()
        rep = m.drive_merge(["x", "y"], f, live=True, write=r.write, label=r.label)
        envs = [c[1] for c in r.calls if c[0] == "write"]
        self.assertEqual([e["ticket"] for e in envs], ["1819"])
        self.assertEqual([x["ticket"] for x in rep["not_checked"]], ["y"])

    def test_the_ticket_is_parsed_from_a_squash_title(self):
        self.assertEqual(m.ticket_of_title("Row 1819: merge driver (#2301)"), "1819")
        for bad in ("merge driver (#2301)", "Row x: a (#1)", "", None, 5):
            self.assertIsNone(m.ticket_of_title(bad), bad)


class QueueLabel(unittest.TestCase):
    def test_the_label_is_written_after_the_event_and_never_in_shadow(self):
        f = table({"1": facts("1", 11), "2": facts("2", 12)})
        r = Rec()
        m.drive_merge(["1"], f, live=False, write=r.write, label=r.label)
        self.assertEqual(r.calls, [])
        r = Rec()
        rep = m.drive_merge(["1"], f, live=True, write=r.write, label=r.label)
        self.assertEqual([c[0] for c in r.calls], ["write", "label"])
        self.assertEqual(r.calls[1], ("label", 11, "queue"))
        self.assertEqual(rep["labeled"], [11])
        r = Rec(boom=["2"])
        rep = m.drive_merge(["2"], f, live=True, write=r.write, label=r.label)
        self.assertEqual(r.calls, [])
        self.assertEqual(rep["labeled"], [])
        with self.assertRaises(m.DriverError):
            m.drive_merge(["1"], f, live=True, write=r.write)           # live needs the label function too


class MergeFailed(unittest.TestCase):
    def ev(self, ticket="1819", head=H, run_id=900):
        return {"type": "MERGE_FAILED", "ticket": ticket, "head": head, "run_id": run_id}

    def test_a_merge_failed_goes_to_rework_once_and_no_ticket_is_not_checked(self):
        got = []
        rw = lambda t, h: got.append((t, h))
        f = table({"1819": facts(), "7": facts("7")})
        evs = [self.ev(), self.ev(ticket=None, run_id=901), self.ev(ticket="8", run_id=902), self.ev(ticket="7", head=H2, run_id=903), {"type": "MERGED", "ticket": "7", "head": H, "run_id": 1}]
        rep = m.drive_merge_failed(evs, f, live=False, rework=rw)
        self.assertEqual((got, rep["shadow"]), ([], True))
        with self.assertRaises(m.DriverError):
            m.drive_merge_failed(evs, f, live=True)
        rep = m.drive_merge_failed(evs, f, live=True, rework=rw)
        self.assertEqual(got, [("1819", H), ("7", H2)])
        self.assertEqual(len(rep["not_checked"]), 2)                     # no ticket, and ticket 8 with no facts
        again = m.drive_merge_failed(evs, f, live=True, rework=rw, done=rep["done"])
        self.assertEqual((len(got), again["skipped"]), (2, ["1819", "7"]))
        bad = m.drive_merge_failed([self.ev()], f, live=True, rework=lambda t, h: 1 / 0)
        self.assertEqual((len(bad["not_checked"]), bad["done"]), (1, []))


class Halving(unittest.TestCase):
    def prs(self):
        return {n: facts(str(n * 10), n, head=chr(96 + n) * 40) for n in (1, 2, 3)}

    def test_the_halving_uses_the_real_combined_result_and_an_unknown_run_settles_nothing(self):
        pf = self.prs()
        ok = {"status": "completed", "conclusion": "success", "run_id": 50}
        red = {"status": "completed", "conclusion": "failure", "run_id": 51}
        runs = {(1, 2, 3): red, (1,): ok, (2, 3): red, (2,): red, (3,): ok}
        rep = m.drive_halving([1, 2, 3], lambda g: runs.get(tuple(g)), lambda n: pf[n])
        self.assertEqual([(e["event"]["type"], e["ticket"]) for e in rep["events"]], [("MERGED", "10"), ("MERGE_FAILED", "20"), ("MERGED", "30")])
        self.assertTrue(rep["settled"])
        self.assertEqual(rep["shadow"], True)
        for unknown in (None, {"status": "in_progress", "conclusion": None, "run_id": 52}, {"status": "completed", "conclusion": "cancelled", "run_id": 53}):
            runs2 = dict(runs)
            runs2[(2,)] = unknown
            rep = m.drive_halving([1, 2, 3], lambda g: runs2.get(tuple(g)), lambda n: pf[n])
            self.assertEqual(rep["events"], [], unknown)
            self.assertFalse(rep["settled"])
            self.assertTrue(rep["not_checked"])
        self.assertEqual(m.drive_halving([], lambda g: None, lambda n: None)["events"], [])

    def test_live_halving_writes_only_a_settled_batch(self):
        pf = self.prs()
        runs = {(1, 2): {"status": "completed", "conclusion": "failure", "run_id": 60}, (1,): {"status": "completed", "conclusion": "success", "run_id": 61}, (2,): {"status": "completed", "conclusion": "failure", "run_id": 62}}
        got = []
        with self.assertRaises(m.DriverError):
            m.drive_halving([1, 2], lambda g: runs.get(tuple(g)), lambda n: pf[n], live=True)
        rep = m.drive_halving([1, 2], lambda g: runs.get(tuple(g)), lambda n: pf[n], live=True, write=got.append)
        self.assertEqual([e["event"]["type"] for e in got], ["MERGED", "MERGE_FAILED"])
        self.assertEqual(rep["written"], ["10", "20"])
        got2 = []
        m.drive_halving([1, 2], lambda g: runs.get(tuple(g)) if tuple(g) != (1,) else None, lambda n: pf[n], live=True, write=got2.append)
        self.assertEqual(got2, [])


class Keys(unittest.TestCase):
    def test_the_same_sweep_twice_writes_once_and_a_failed_write_is_retried(self):
        f = table({"1": facts("1", 11), "2": facts("2", 12)})
        r = Rec(boom=["2"])
        rep = m.drive_merge(["1", "2"], f, live=True, write=r.write, label=r.label)
        self.assertEqual(rep["written"], ["1"])
        self.assertEqual(len(rep["done"]), 1)
        r.boom.clear()
        r.calls.clear()
        rep2 = m.drive_merge(["1", "2"], f, live=True, write=r.write, label=r.label, done=rep["done"])
        self.assertEqual((rep2["written"], rep2["skipped"]), (["2"], ["1"]))
        self.assertEqual([c[1]["ticket"] for c in r.calls if c[0] == "write"], ["2"])
        r.calls.clear()
        rep3 = m.drive_merge(["1", "2"], f, live=True, write=r.write, label=r.label, done=rep2["done"])
        self.assertEqual((r.calls, rep3["written"], rep3["skipped"]), ([], [], ["1", "2"]))
        f2 = table({"1": facts("1", 11, head=H2)})                      # a new head is a new key
        rep4 = m.drive_merge(["1"], f2, live=True, write=r.write, label=r.label, done=rep3["done"])
        self.assertEqual(rep4["written"], ["1"])


class Envelope(unittest.TestCase):
    def test_the_events_are_ledger_envelopes_with_the_ids_of_ap6_and_the_module_is_pure(self):
        r = Rec()
        m.drive_merge(["1819"], table({"1819": facts()}), live=True, write=r.write, label=r.label)
        env = r.calls[0][1]
        self.assertIsNone(ledger._problem(env))
        self.assertEqual((env["ticket"], env["source"], env["source_id"], env["ts"]), ("1819", "github", "pr:77:queued:%s" % H, TS))
        self.assertEqual((env["event"]["type"], env["event"]["result"], env["event"]["head"]), ("MERGE_QUEUED", "pass", H))
        self.assertIn(env["role"], ledger.LEDGER_ROLES)
        self.assertTrue(env["actor"])
        got = []
        pf = {1: facts("10", 1)}
        run = {"status": "completed", "conclusion": "failure", "run_id": 900}
        m.drive_halving([1], lambda g: run, lambda n: pf[n], live=True, write=got.append)
        e = got[0]
        self.assertIsNone(ledger._problem(e))
        self.assertEqual((e["event"]["type"], e["event"]["result"], e["source_id"], e["event"]["head"]), ("MERGE_FAILED", "fail", "mergefail:900", H))
        src = inspect.getsource(m)
        mods = {n.module if isinstance(n, ast.ImportFrom) else a.name for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in getattr(n, "names", [None])}
        for bad in ("tower", "tower.dume_client", "subprocess", "urllib", "requests", "time", "datetime", "sqlite3"):
            self.assertNotIn(bad, mods)
        self.assertNotIn("dume_client", src)
        self.assertIn("LIMIT", m.__doc__)
        self.assertEqual(inspect.signature(m.drive_merge).parameters["live"].default, False)


class TheGate(unittest.TestCase):
    def run_both(self, **more):
        out = []
        for live in (False, True):
            r = Rec()
            rep = m.drive_merge(["1"], table({"1": facts("1", 11, **more)}), live=live, write=r.write, label=r.label)
            out.append((r, rep))
        return out

    def refused(self, why, **more):
        for r, rep in self.run_both(**more):
            self.assertEqual(r.calls, [])
            self.assertEqual((rep["written"], rep["labeled"]), ([], []))
            self.assertEqual(len(rep["not_checked"]), 1)
            self.assertIn(why, rep["not_checked"][0]["why"])

    def test_ci_red_is_not_checked(self):
        for ci in ("failure", "cancelled", None, ""):
            self.refused("Tests passed is not green", ci=ci)
        d = facts("1", 11)
        del d["ci"]
        r = Rec()
        rep = m.drive_merge(["1"], table({"1": d}), live=True, write=r.write, label=r.label)
        self.assertEqual((r.calls, len(rep["not_checked"])), ([], 1))

    def test_a_hold_is_not_checked(self):
        self.refused("held", hold=True)
        self.refused("held: waiting for a decision", hold="waiting for a decision")

    def test_a_missing_hold_is_not_checked(self):
        for key in ("hold", "read", "ci"):
            d = facts("1", 11)
            del d[key]
            for live in (False, True):
                r = Rec()
                rep = m.drive_merge(["1"], table({"1": d}), live=live, write=r.write, label=r.label)
                self.assertEqual(r.calls, [])
                self.assertEqual((rep["written"], rep["labeled"]), ([], []))
                self.assertEqual(len(rep["not_checked"]), 1)
                if key == "hold":
                    self.assertIn("hold", rep["not_checked"][0]["why"])
        for falsy in (None, False, ""):
            (rs, _), (rl, _) = self.run_both(hold=falsy)
            self.assertEqual([c[0] for c in rl.calls], ["write", "label"])

    def test_no_read_approve_is_not_checked(self):
        self.refused("no READ APPROVE", read=None)
        self.refused("no READ APPROVE", read={"sha8": H[:8], "verdict": "CHANGES"})
        self.refused("no READ APPROVE", read={"sha8": H[:8]})

    def test_a_read_on_an_old_head_is_not_checked(self):
        self.refused("READ is on an older head", read={"sha8": H2[:8], "verdict": "APPROVE"})

    def test_all_three_gates_met_queues_as_before(self):
        (rs, reps), (rl, repl) = self.run_both()
        self.assertEqual((rs.calls, reps["shadow"], reps["not_checked"]), ([], True, []))
        self.assertEqual([c[0] for c in rl.calls], ["write", "label"])
        self.assertEqual(rl.calls[0][1]["event"]["type"], "MERGE_QUEUED")
        self.assertEqual(rl.calls[1], ("label", 11, "queue"))
        self.assertEqual((repl["written"], repl["labeled"], repl["not_checked"]), (["1"], [11], []))


class ReviewRound2(unittest.TestCase):
    def test_a_label_that_raised_after_a_good_write_is_retried_next_sweep(self):
        f = table({"1": facts("1", 11)})
        r = Rec()
        calls = []

        def bad_label(pr, name):
            calls.append(pr)
            raise RuntimeError("github down")
        rep = m.drive_merge(["1"], f, live=True, write=r.write, label=bad_label)
        self.assertEqual((rep["written"], rep["labeled"], len(rep["not_checked"])), (["1"], [], 1))
        r2 = Rec()
        rep2 = m.drive_merge(["1"], f, live=True, write=r2.write, label=r2.label, done=rep["done"])
        self.assertIn(("label", 11, "queue"), r2.calls)                  # label retried, not skipped
        self.assertEqual(rep2["labeled"], [11])
        r3 = Rec()
        rep3 = m.drive_merge(["1"], f, live=True, write=r3.write, label=r3.label, done=rep2["done"])
        self.assertEqual((r3.calls, rep3["skipped"]), ([], ["1"]))       # both done: nothing more

    def test_two_merge_failed_for_one_ticket_and_head_with_different_run_ids_are_two_keys(self):
        got = []
        f = table({"1819": facts()})
        evs = [{"type": "MERGE_FAILED", "ticket": "1819", "head": H, "run_id": 900}, {"type": "MERGE_FAILED", "ticket": "1819", "head": H, "run_id": 901}]
        rep = m.drive_merge_failed(evs, f, live=True, rework=lambda t, h: got.append((t, h)))
        self.assertEqual(len(got), 2)
        self.assertEqual(len(set(rep["done"])), 2)
        again = m.drive_merge_failed(evs, f, live=True, rework=lambda t, h: got.append((t, h)), done=rep["done"])
        self.assertEqual((len(got), again["skipped"]), (2, ["1819", "1819"]))

    def test_halving_in_progress_with_conclusion_success_is_unknown(self):
        pf = {1: facts("10", 1)}
        run = {"status": "in_progress", "conclusion": "success", "run_id": 70}
        rep = m.drive_halving([1], lambda g: run, lambda n: pf[n])
        self.assertEqual(rep["events"], [])
        self.assertFalse(rep["settled"])
        self.assertTrue(rep["not_checked"])

    def test_halving_a_short_or_missing_head_is_not_checked(self):
        run = {"status": "completed", "conclusion": "success", "run_id": 71}
        for head in ("abc123", None, ""):
            pf = {1: facts("10", 1, head=head)}
            rep = m.drive_halving([1], lambda g: run, lambda n: pf[n])
            self.assertEqual(rep["events"], [], head)
            self.assertFalse(rep["settled"], head)
            self.assertTrue(rep["not_checked"], head)

    def test_live_halving_with_an_unsettled_batch_writes_nothing_even_with_some_pr_facts(self):
        pf = {1: facts("10", 1)}                                         # PR 2 has no facts
        runs = {(1, 2): {"status": "completed", "conclusion": "failure", "run_id": 72}, (1,): {"status": "completed", "conclusion": "success", "run_id": 73}, (2,): {"status": "completed", "conclusion": "failure", "run_id": 74}}
        got = []
        rep = m.drive_halving([1, 2], lambda g: runs.get(tuple(g)), lambda n: pf.get(n), live=True, write=got.append)
        self.assertEqual((got, rep["written"], rep["settled"]), ([], [], False))
        self.assertTrue(rep["not_checked"])

    def test_halving_a_missing_run_id_is_not_checked_and_no_none_ids(self):
        pf = {1: facts("10", 1), 2: facts("20", 2)}
        runs = {(1, 2): {"status": "completed", "conclusion": "failure"}, (1,): {"status": "completed", "conclusion": "success", "run_id": 75}, (2,): {"status": "completed", "conclusion": "failure"}}
        got = []
        rep = m.drive_halving([1, 2], lambda g: runs.get(tuple(g)), lambda n: pf[n], live=True, write=got.append)
        for e in rep["events"]:
            self.assertNotIn("None", e["source_id"])
        self.assertFalse(rep["settled"])
        self.assertEqual(got, [])
        self.assertTrue(rep["not_checked"])

    def test_the_docstring_says_halving_has_no_done_set(self):
        doc = m.__doc__
        self.assertTrue(any("LIMIT" in ln and "halving" in ln and "done" in ln for ln in doc.splitlines()))

class SweepAndLedgerDedup(unittest.TestCase):
    def test_the_same_ticket_twice_in_one_sweep_writes_and_labels_once(self):
        f = table({"1": facts("1", 11)})
        r = Rec()
        rep = m.drive_merge(["1", "1"], f, live=True, write=r.write, label=r.label)
        self.assertEqual([c[0] for c in r.calls], ["write", "label"])
        self.assertEqual((rep["written"], rep["labeled"], rep["skipped"]), (["1"], [11], ["1"]))
        self.assertEqual(rep["done"], ["1|11|%s|queued" % H])

    def test_the_same_ticket_twice_in_one_sweep_with_a_raising_label_writes_once_and_retries_the_label(self):
        f = table({"1": facts("1", 11)})
        calls, tries = [], []

        def label(pr, name):
            tries.append(pr)
            if len(tries) == 1:
                raise RuntimeError("label down")
        rep = m.drive_merge(["1", "1"], f, live=True, write=calls.append, label=label)
        self.assertEqual(len(calls), 1)                                  # the in-sweep written mark stops a second write
        self.assertEqual((tries, rep["labeled"], rep["skipped"]), ([11, 11], [11], []))
        self.assertEqual(len(rep["not_checked"]), 1)
        self.assertEqual(rep["done"], ["1|11|%s|written" % H, "1|11|%s|queued" % H])
        calls2, tries2 = [], []

        def always_down(pr, name):
            tries2.append(pr)
            raise RuntimeError("label down")
        rep2 = m.drive_merge(["1", "1"], f, live=True, write=calls2.append, label=always_down)
        self.assertEqual((len(calls2), tries2, rep2["labeled"]), (1, [11, 11], []))
        self.assertEqual((len(rep2["not_checked"]), rep2["done"]), (2, ["1|11|%s|written" % H]))

    def test_merge_failed_in_shadow_records_no_done_and_calls_no_rework(self):
        called = []
        ev = {"type": "MERGE_FAILED", "ticket": "1819", "head": H, "run_id": 900}
        rep = m.drive_merge_failed([ev, ev], table({"1819": facts()}), live=False, rework=lambda t, h: called.append((t, h)))
        self.assertEqual((called, rep["done"], rep["reworked"], rep["skipped"], rep["not_checked"]), ([], [], [], [], []))
        self.assertTrue(rep["shadow"])
        live = m.drive_merge_failed([ev, ev], table({"1819": facts()}), live=True, rework=lambda t, h: called.append((t, h)))
        self.assertEqual((called, live["reworked"], live["skipped"]), ([("1819", H)], ["1819"], ["1819"]))

    def test_halving_twice_gives_identical_envelopes_and_the_ledger_dedups_them(self):
        from tests.p0_helpers import mem
        pf = {n: facts(str(n * 10), n, head=chr(96 + n) * 40) for n in (1, 2)}
        runs = {(1, 2): {"status": "completed", "conclusion": "failure", "run_id": 60}, (1,): {"status": "completed", "conclusion": "success", "run_id": 61}, (2,): {"status": "completed", "conclusion": "failure", "run_id": 62}}
        sweeps = []
        for _ in range(2):
            got = []
            rep = m.drive_halving([1, 2], lambda g: runs.get(tuple(g)), lambda n: pf[n], live=True, write=got.append)
            self.assertTrue(rep["settled"])
            sweeps.append(got)
        self.assertEqual(sweeps[0], sweeps[1])                           # no done set: the second sweep writes the same envelopes again
        self.assertEqual([e["source_id"] for e in sweeps[0]], ["pr:1:merged-run:61", "mergefail:62"])
        con = mem()
        merged, failed = sweeps[0]
        first = ledger.submit(con, failed)
        again = ledger.submit(con, dict(failed))
        self.assertEqual(again["status"], "duplicate", (first, again))
        if first["status"] == "accepted":
            self.assertEqual(again["seq"], first["seq"])
        other = dict(failed, ts=failed["ts"] + 1)                        # same id, other content
        self.assertEqual(ledger.submit(con, other)["status"], "rejected")
        m1 = ledger.submit(con, merged)
        m2 = ledger.submit(con, dict(merged))
        self.assertEqual(m2["status"], "duplicate", (m1, m2))
        self.assertEqual(m2["seq"], m1["seq"])


if __name__ == "__main__":
    unittest.main()
