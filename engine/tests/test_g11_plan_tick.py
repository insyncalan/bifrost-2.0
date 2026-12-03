"""Row 2046 (G11): tools/plan_tick.py, the headless /plan step: build order, parallel groups, dependencies, files likely touched.
The guard and the bucket are fakes (as in test_g11_pickup_p_rank.py): no live KV, no tower, no Dum-E. No test is skipped.

Interface these tests pin (the tool is not built yet):
    plan_tick.main(argv, ledger=<KVLedger>, now=<datetime>, out=<callable>) -> exit code
    argv: --state-dir DIR --plan FILE [--apply]
    DIR/plan-tick.stop (kill switch), DIR/plan-tick-runs.jsonl (run log), DIR/plan-tick.lock (lock, apply only)
    FILE: one json object {ticket: {"depends_on": [ticket text, ...], "files_likely": [path text, ...]}}: the /plan research, never ledger rows
    row fields written: rank, build_order, parallel_group, depends_on, files_likely, rank_reason, rank_at"""
import datetime
import fcntl
import hashlib
import json
import os
import re
import signal
import sys
import tempfile
import unittest
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
from kvfake_merge import Bucket  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=DUBAI)
PLAN_FIELDS = {"rank", "build_order", "parallel_group", "depends_on", "files_likely", "rank_reason", "rank_at"}
REFUSED_APPLY = "REFUSED: --apply needs 3 clean dry runs in a row"
SUMMARY = re.compile(r"^plan-tick \d{4}-\d\d-\d\d \d\d:\d\d mode=(dry|apply) rows=(\d+) planned=(\d+) written=(\d+) not_checked=(\d+)$")
CLEAN = json.dumps({"ts": "2026-12-03 11:00", "mode": "dry", "rc": 0, "summary": "plan-tick x"}, sort_keys=True)
SENTINELS = ("SECRET-TITLE-QX", "SECRET-OWNER-QX", "SECRET-NOTE-QX")


def tool():
    import plan_tick
    return plan_tick


class FakeGuard:
    """Stands in for ledger_guard: records every write call, touches no store."""
    def __init__(self):
        self.calls = []

    async def write(self, b, key, new, **kw):
        self.calls.append(dict(key=key, new=new, **kw))
        return 99


class NoDirectBucket(Bucket):
    async def put(self, *a, **k):
        raise AssertionError("direct bucket put")

    async def create(self, *a, **k):
        raise AssertionError("direct bucket create")

    async def update(self, *a, **k):
        raise AssertionError("direct bucket update")


def ledger(rows):
    b = NoDirectBucket(rows)
    g = FakeGuard()
    k = kv_ledger.KVLedger(b, g, by="t")
    weakref.finalize(k, k.loop.close)
    return k, g, b


def row(stage=1, p="P1", **kw):
    return dict({"stage": stage, "p": p, "title": SENTINELS[0], "owner": SENTINELS[1], "note": SENTINELS[2]}, **kw)


def hint(deps=(), files=()):
    return {"depends_on": list(deps), "files_likely": list(files)}


def slurp(path):
    if not os.path.isfile(path):      # a FIFO would block the read for ever
        return None
    with open(path, "rb") as f:
        return f.read()


def source_digest():
    h = hashlib.sha256()
    for top in ("tools", os.path.join("engine", "bifrost")):
        for d, dirs, files in os.walk(os.path.join(ROOT, top)):
            dirs[:] = sorted(x for x in dirs if x != "__pycache__")
            for f in sorted(files):
                if f.endswith(".pyc"):
                    continue
                p = os.path.join(d, f)
                h.update(p.encode())
                with open(p, "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = td.name
        self.sd = os.path.join(self.dir, "state")
        os.mkdir(self.sd)
        self.plan = os.path.join(self.dir, "plan.json")

    def log_path(self):
        return os.path.join(self.sd, "plan-tick-runs.jsonl")

    def stop_path(self):
        return os.path.join(self.sd, "plan-tick.stop")

    def put_log(self, lines):
        with open(self.log_path(), "w") as f:
            f.write("".join(x + "\n" for x in lines))

    def put_plan(self, obj):
        with open(self.plan, "w") as f:
            json.dump(obj, f)

    def log_entries(self):
        if not os.path.exists(self.log_path()):
            return []
        with open(self.log_path()) as f:
            return [json.loads(x) for x in f.read().splitlines() if x.strip()]

    def run_tool(self, rows, plan, apply=False, extra=(), kv=None):
        if plan is not None:
            self.put_plan(plan)
        k, g, b = kv or ledger(rows)
        out = []
        argv = ["--state-dir", self.sd, "--plan", self.plan] + (["--apply"] if apply else []) + list(extra)
        code = tool().main(argv, ledger=k, now=NOW, out=out.append)
        return code, out, g, b

    def run_apply(self, rows, plan, **kw):
        self.put_log([CLEAN] * 3)
        return self.run_tool(rows, plan, apply=True, **kw)

    def written(self, g):
        return {c["key"]: c["new"] for c in g.calls}


class Ap1Dry(Base):
    def test_dry_run_writes_nothing(self):
        rows = {"10": row(1, "P1"), "20": row(0, "P0"), "30": row(2, "P0")}
        plan = {"10": hint(), "20": hint()}
        code, out, g, b = self.run_tool(rows, plan)
        self.assertEqual(code, 0, out)
        self.assertEqual(g.calls, [])
        self.assertEqual(b.updates, [])
        self.assertEqual(sorted(os.listdir(self.sd)), ["plan-tick-runs.jsonl"])      # no lock, no other file
        e = self.log_entries()
        self.assertEqual(len(e), 1)
        self.assertEqual((e[0]["mode"], e[0]["rc"]), ("dry", 0))
        m = SUMMARY.match(out[-1])
        self.assertTrue(m, out)
        self.assertEqual(m.groups(), ("dry", "2", "2", "0", "0"))      # rows=2: the stage 2 row is not counted
        self.assertEqual(sorted(os.listdir(self.dir)), ["plan.json", "state"])
        for t, r in rows.items():
            self.assertEqual(b.row(t), r)

    def test_dry_is_the_default_and_apply_is_the_only_switch(self):
        rows = {"10": row(1)}
        code, out, g, b = self.run_tool(rows, {"10": hint()}, extra=["--dry"])
        self.assertEqual(code, 2)      # an unknown flag is REFUSED, never read as apply
        self.assertEqual(g.calls, [])
        self.assertEqual(os.listdir(self.sd), [])

    def test_missing_state_dir_or_plan_file_is_refused(self):
        k, g, b = ledger({"10": row(1)})
        out = []
        self.assertEqual(tool().main(["--state-dir", os.path.join(self.dir, "nope"), "--plan", self.plan], ledger=k, now=NOW, out=out.append), 2)
        self.assertTrue(out and out[0].startswith("REFUSED: "), out)
        out = []
        code = tool().main(["--state-dir", self.sd, "--plan", os.path.join(self.dir, "nope.json")], ledger=k, now=NOW, out=out.append)
        self.assertEqual(code, 2)
        self.assertTrue(any(x.startswith(("REFUSED: ", "NOT CHECKED: ")) for x in out), out)
        self.assertEqual(g.calls, [])

    def test_stop_file_runs_nothing_even_for_dry(self):
        open(self.stop_path(), "w").close()
        code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()})
        self.assertEqual(code, 0)
        self.assertEqual(g.calls, [])
        self.assertEqual(len(out), 1)
        self.assertIn("plan-tick.stop", out[0])
        self.assertEqual([x["mode"] for x in self.log_entries()], ["stopped"])


class Ap2ApplyGate(Base):
    def refused(self, rows=None):
        rows = rows or {"10": row(1), "20": row(0)}
        before = slurp(self.log_path())
        code, out, g, b = self.run_tool(rows, {"10": hint(), "20": hint()}, apply=True)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))
        self.assertEqual(g.calls, [])
        self.assertEqual(b.updates, [])
        after = slurp(self.log_path())
        self.assertEqual(before, after)      # a refusal leaves the run log as it was

    def test_apply_needs_three_clean_dry_runs_and_no_stop_file(self):
        self.refused()                                          # no run log at all
        self.put_log([CLEAN] * 2)
        self.refused()                                          # only 2
        self.put_log([CLEAN] * 3 + [json.dumps({"mode": "dry", "rc": 2})])
        self.refused()                                          # the last run is not clean
        self.put_log([CLEAN, json.dumps({"mode": "dry", "rc": 2}), CLEAN, CLEAN])
        self.refused()                                          # 2 clean after a failure
        self.put_log([CLEAN] * 2 + [json.dumps({"mode": "apply", "rc": 0})])
        self.refused()                                          # an apply run is not a dry run
        self.put_log([CLEAN] * 2 + [json.dumps({"mode": "stopped", "rc": 0})])
        self.refused()
        self.put_log([CLEAN] * 2 + ["{not json"])
        self.refused()                                          # an odd log is not clean
        self.put_log([CLEAN] * 3)
        code, out, g, b = self.run_tool({"10": row(1), "20": row(0)}, {"10": hint(), "20": hint()}, apply=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.written(g)), ["10", "20"])
        # the stop file wins over 3 clean runs: nothing written, exit 0, mode stopped
        self.put_log([CLEAN] * 3)
        with open(self.stop_path(), "w") as f:
            f.write("x")
        code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()}, apply=True)
        self.assertEqual((code, g.calls), (0, []))
        self.assertNotIn(REFUSED_APPLY, out)
        self.assertEqual(self.log_entries()[-1]["mode"], "stopped")

    def test_run_log_that_is_a_symlink_or_fifo_is_not_clean(self):
        real = os.path.join(self.dir, "real.jsonl")
        with open(real, "w") as f:
            f.write((CLEAN + "\n") * 3)
        os.symlink(real, self.log_path())
        self.refused()
        os.unlink(self.log_path())
        os.mkfifo(self.log_path())
        signal.alarm(10)
        try:
            self.refused()
        finally:
            signal.alarm(0)

    def test_held_lock_runs_nothing_and_exits_0(self):
        self.put_log([CLEAN] * 3)
        fd = os.open(os.path.join(self.sd, "plan-tick.lock"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()}, apply=True)
        self.assertEqual((code, g.calls), (0, []))
        self.assertEqual(len(out), 1)
        self.assertIn("lock", out[0])


class Ap3Apply(Base):
    def test_apply_writes_the_plan_fields_through_the_guarded_writer(self):
        rows = {"10": row(1, "P1", extra="keep"), "20": row(0, "P0", sub_state=None), "30": row(2, "P0"), "40": row(1, "P2")}
        plan = {"10": hint(["20"], ["a.py"]), "20": hint([], ["b.py"]), "40": hint([], ["a.py", "c.py"])}
        code, out, g, b = self.run_apply(rows, plan)
        self.assertEqual(code, 0, out)
        w = self.written(g)
        self.assertEqual(sorted(w), ["10", "20", "40"])      # the stage 2 row is not written
        self.assertEqual(len(g.calls), 3)      # one guard.write per row
        self.assertEqual(b.updates, [])      # a direct bucket write would have raised
        for c in g.calls:
            self.assertEqual((c["by"], c["mode"], c["cmd"]), ("t", "update", "plan_tick"))
            self.assertEqual(c["last"], b.d[c["key"]][1])      # compare-and-set on the revision read
            self.assertEqual(c["old"], rows[c["key"]])
            new = c["new"]
            self.assertTrue(PLAN_FIELDS <= set(new), new)
            self.assertEqual({k: v for k, v in new.items() if k not in PLAN_FIELDS}, rows[c["key"]])      # every other field kept
            for f in ("rank", "build_order", "parallel_group"):
                self.assertTrue(type(new[f]) is int and new[f] >= 0, (f, new[f]))
            self.assertIsInstance(new["rank_reason"], str)
            self.assertTrue(new["rank_reason"].strip() and "\n" not in new["rank_reason"])
            self.assertIn("2026-12-03", str(new["rank_at"]))
            kv_ledger.check_rank(new["rank"])      # the same check the guarded writer of row 2045 applies
        self.assertEqual(w["10"]["depends_on"], ["20"])
        self.assertEqual(w["10"]["files_likely"], ["a.py"])
        self.assertEqual(w["20"]["depends_on"], [])
        m = SUMMARY.match(out[-1])
        self.assertEqual(m.groups(), ("apply", "3", "3", "3", "0"), out)
        e = self.log_entries()[-1]
        self.assertEqual((e["mode"], e["rc"]), ("apply", 0))

    def test_apply_with_a_failed_write_is_not_checked_and_goes_on(self):
        rows = {"10": row(1, "P0"), "20": row(1, "P1")}
        k, g, b = ledger(rows)
        real = g.write

        async def flaky(bk, key, new, **kw):
            if key == "10":
                raise RuntimeError("boom")
            return await real(bk, key, new, **kw)
        g.write = flaky
        code, out, g, b = self.run_apply(rows, {"10": hint(), "20": hint()}, kv=(k, g, b))
        self.assertEqual(code, 2)
        self.assertEqual(list(self.written(g)), ["20"])
        self.assertTrue([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")], out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "2", "2", "1", "1"))
        self.assertFalse(any("Traceback" in x for x in out))


class Ap4NoStageNoSource(Base):
    def test_never_writes_stage_or_source(self):
        rows = {"10": row(1, "P1", sub_state=None), "20": row(0, "P0")}
        before = source_digest()
        code, out, g, b = self.run_apply(rows, {"10": hint(["20"], ["tools/x.py"]), "20": hint()})
        self.assertEqual(code, 0, out)
        for c in g.calls:
            self.assertEqual(c["new"]["stage"], rows[c["key"]]["stage"])
            self.assertEqual(c["new"].get("sub_state"), rows[c["key"]].get("sub_state"))
        self.assertEqual(before, source_digest())      # tools/ and engine/bifrost/ unchanged by an apply run
        self.assertEqual(sorted(os.listdir(self.dir)), ["plan.json", "state"])
        # a plan that tries to set the stage is refused, not copied
        code, out, g, b = self.run_apply(rows, {"10": dict(hint(), stage=2)})
        self.assertEqual(code, 2)
        self.assertEqual(g.calls, [])

    def test_plan_file_naming_a_source_path_is_data_only(self):
        rows = {"10": row(1)}
        marker = os.path.join(self.dir, "must-not-exist.py")
        code, out, g, b = self.run_apply(rows, {"10": hint([], [marker])})
        self.assertFalse(os.path.exists(marker))      # files_likely is a text field, never opened or created


class Ap5NotChecked(Base):
    def test_unreadable_row_is_not_checked_and_the_run_continues(self):
        k, g, b = ledger({"10": row(1, "P1"), "20": row(1, "P0"), "30": row(1, "P2")})
        b.d["20"] = (b"{not json", 9)
        code, out, g, b = self.run_tool(None, {"10": hint(), "20": hint(), "30": hint()}, kv=(k, g, b))
        self.assertEqual(code, 2)      # a NOT CHECKED run is not a clean dry run
        nc = [x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]
        self.assertEqual(len(nc), 1, out)
        self.assertEqual([x for x in out if "ticket 20" in x and x not in nc], [])
        self.assertTrue(nc[0].split(": ", 2)[2].strip())      # a reason is given
        self.assertNotIn("\n", nc[0])
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "2", "0", "1"))
        self.assertEqual(g.calls, [])
        self.assertEqual(self.log_entries()[-1]["rc"], 2)
        # a failing apply: the good rows are still written, the bad one is not
        code, out, g, b = self.run_apply(None, {"10": hint(), "20": hint(), "30": hint()}, kv=(k, g, b))
        self.assertEqual(sorted(self.written(g)), ["10", "30"])
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "2", "2", "2", "1"))

    def test_a_row_with_no_stage_or_a_bad_stage_is_not_checked(self):
        rows = {"10": {"p": "P1"}, "20": dict(row(1, "P1"), stage="x"), "30": row(True), "40": row(99), "50": row(1), "60": []}
        code, out, g, b = self.run_tool(rows, {t: hint() for t in rows})
        self.assertEqual(code, 2)
        for t in ("10", "20", "30", "40"):
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket %s: " % t)]), 1, (t, out))
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "1", "1", "0", "4"))      # only 50 is planned

    def test_rows_at_other_stages_are_ignored_without_a_line(self):
        rows = {"10": row(2), "20": row(3), "30": row(5), "40": row(6), "50": row(1)}
        code, out, g, b = self.run_tool(rows, {"50": hint()})
        self.assertEqual(code, 0, out)
        self.assertEqual([x for x in out if "NOT CHECKED" in x], [])
        for t in ("10", "20", "30", "40"):
            self.assertFalse(any("ticket %s" % t in x for x in out), out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "1", "1", "0", "0"))

    def test_row_missing_from_the_plan_file_is_not_checked(self):
        rows = {"10": row(1), "20": row(1)}
        code, out, g, b = self.run_apply(rows, {"10": hint()})
        self.assertEqual(code, 2)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(list(self.written(g)), ["10"])

    def test_bad_plan_entries_are_not_checked_per_ticket(self):
        bad = [{"depends_on": "20", "files_likely": []}, {"depends_on": [True], "files_likely": []},
               {"depends_on": [["20"]], "files_likely": []}, {"depends_on": ["abc"], "files_likely": []},
               {"depends_on": ["10"], "files_likely": []},      # a ticket cannot depend on itself
               {"depends_on": {"20": 1}, "files_likely": []}, {"depends_on": [], "files_likely": "a.py"},
               {"depends_on": [], "files_likely": [1]}, {"depends_on": [], "files_likely": [None]},
               {"depends_on": [], "files_likely": [""]}, {"depends_on": []}, {"files_likely": []}, [], None, "x", 7, True]
        for entry in bad:
            rows = {"10": row(1, "P0"), "20": row(1, "P1")}
            code, out, g, b = self.run_apply(rows, {"10": entry, "20": hint()})
            self.assertEqual(code, 2, repr(entry))
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")]), 1, (entry, out))
            self.assertEqual(list(self.written(g)), ["20"], repr(entry))
            self.assertFalse(any("Traceback" in x for x in out), repr(entry))

    def test_a_dependency_cycle_is_not_checked_for_its_members_only(self):
        rows = {"10": row(1), "20": row(1), "30": row(1), "40": row(1)}
        plan = {"10": hint(["20"]), "20": hint(["10"]), "30": hint(["10"]), "40": hint()}
        code, out, g, b = self.run_apply(rows, plan)
        self.assertEqual(code, 2)
        self.assertEqual(list(self.written(g)), ["40"])      # 30 waits on a ticket that is not planned: not planned either
        for t in ("10", "20", "30"):
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket %s: " % t)]), 1, (t, out))

    def test_a_plan_file_that_is_not_json_or_not_an_object_is_refused(self):
        for text in ("{not json", "[]", "7", "null", '"x"', ""):
            with open(self.plan, "w") as f:
                f.write(text)
            code, out, g, b = self.run_apply({"10": row(1)}, None)
            self.assertEqual(code, 2, text)
            self.assertTrue(out and out[0].split(": ")[0] in ("REFUSED", "NOT CHECKED"), (text, out))
            self.assertEqual(g.calls, [], text)
            self.assertFalse(any("Traceback" in x for x in out))

    def test_a_non_ticket_key_in_the_plan_file_is_not_a_ticket(self):
        rows = {"10": row(1)}
        code, out, g, b = self.run_apply(rows, {"10": hint(), "_x": hint(), "abc": hint(), "": hint()})
        self.assertEqual(list(self.written(g)), ["10"])


class Ap6Ranks(Base):
    def ranks_of(self, g):
        return {k: v["rank"] for k, v in self.written(g).items()}

    def test_ranks_are_unique_and_follow_p_then_dependencies(self):
        rows = {"10": row(1, "P2"), "20": row(0, "P0"), "30": row(1, "P1"), "40": row(1, "P0"), "50": row(1, None), "60": row(1, "P3")}
        del rows["50"]["p"]
        code, out, g, b = self.run_apply(rows, {t: hint() for t in rows})
        self.assertEqual(code, 0, out)
        r = self.ranks_of(g)
        self.assertEqual(sorted(r.values()), list(range(6)))      # unique ints 0..n-1
        self.assertEqual(sorted(r, key=r.get), ["20", "40", "30", "10", "60", "50"])      # P0 (by ticket), P1, P2, P3, no p last
        bo = {k: v["build_order"] for k, v in self.written(g).items()}
        self.assertEqual(sorted(bo, key=bo.get), sorted(r, key=r.get))
        self.assertEqual(len(set(bo.values())), 6)
        # an old rank on the row never decides: the tool ranks again from p and the plan
        rows2 = {"10": row(1, "P1", rank=0), "20": row(1, "P0", rank=5), "30": row(1, "P1", rank=True), "40": row(1, "P1", rank=-3)}
        self.put_log([CLEAN] * 3)
        code, out, g, b = self.run_tool(rows2, {t: hint() for t in rows2}, apply=True)
        r = self.ranks_of(g)
        self.assertEqual(sorted(r, key=r.get), ["20", "10", "30", "40"])
        self.assertEqual(sorted(r.values()), [0, 1, 2, 3])
        self.assertTrue(all(type(v) is int for v in r.values()))
        self.assertEqual(code, 0, out)      # a bad stored rank is overwritten, not a failure of the run

    def test_a_p0_ticket_that_waits_on_a_p3_ticket_ranks_after_it(self):
        rows = {"10": row(1, "P0"), "20": row(1, "P3"), "30": row(1, "P1")}
        code, out, g, b = self.run_apply(rows, {"10": hint(["20"]), "20": hint(), "30": hint()})
        r = self.ranks_of(g)
        self.assertLess(r["20"], r["10"])
        self.assertEqual(sorted(r.values()), [0, 1, 2])

    def test_one_row_and_no_row_runs(self):
        code, out, g, b = self.run_apply({"10": row(1, "P3")}, {"10": hint()})
        self.assertEqual(self.ranks_of(g), {"10": 0})
        code, out, g, b = self.run_tool({}, {})
        self.assertEqual(code, 0, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "0", "0", "0", "0"))

    def test_same_input_gives_the_same_ranks(self):
        rows = {str(i): row(1, "P%d" % (i % 4)) for i in range(10, 30)}
        plan = {t: hint([str(int(t) - 1)] if int(t) % 3 == 0 else [], ["f%d.py" % (int(t) % 4)]) for t in rows}
        first = None
        for _ in range(2):
            self.put_log([CLEAN] * 3)
            code, out, g, b = self.run_tool(rows, plan, apply=True)
            cur = {k: (v["rank"], v["build_order"], v["parallel_group"]) for k, v in self.written(g).items()}
            self.assertEqual(code, 0, out)
            self.assertEqual(first is None or first == cur, True)
            first = cur


class Ap7Order(Base):
    def test_dependency_order_and_file_clash_groups(self):
        rows = {"100": row(1, "P0"), "200": row(1, "P3"), "300": row(1, "P1"), "400": row(1, "P0"), "500": row(1, "P2"), "600": row(0, "P2")}
        plan = {"100": hint(["200"], ["a.py"]), "200": hint([], ["b.py"]), "300": hint([], ["a.py", "z.py"]),
                "400": hint(["100", "600"], ["c.py"]), "500": hint([], ["d.py"]), "600": hint([], ["e.py"])}
        code, out, g, b = self.run_apply(rows, plan)
        self.assertEqual(code, 0, out)
        w = self.written(g)
        self.assertEqual(sorted(w), sorted(rows))
        for t, h in plan.items():
            for d in h["depends_on"]:
                self.assertLess(w[d]["rank"], w[t]["rank"], (d, t))
                self.assertLess(w[d]["build_order"], w[t]["build_order"], (d, t))
                self.assertLess(w[d]["parallel_group"], w[t]["parallel_group"], (d, t))      # a ticket cannot run beside what it waits on
        for a in plan:
            for c in plan:
                if a < c and set(plan[a]["files_likely"]) & set(plan[c]["files_likely"]):
                    self.assertNotEqual(w[a]["parallel_group"], w[c]["parallel_group"], (a, c))
        for t in w:
            self.assertTrue(type(w[t]["parallel_group"]) is int and w[t]["parallel_group"] >= 1)

    def test_tickets_with_nothing_in_common_share_one_group(self):
        rows = {"10": row(1), "20": row(1), "30": row(1)}
        code, out, g, b = self.run_apply(rows, {"10": hint([], ["a.py"]), "20": hint([], ["b.py"]), "30": hint([], [])})
        self.assertEqual({v["parallel_group"] for v in self.written(g).values()}, {1})

    def test_a_chain_and_an_equal_file_list_never_share_a_group(self):
        rows = {str(t): row(1) for t in (1, 2, 3, 4)}
        plan = {"1": hint([], ["x"]), "2": hint(["1"], ["y"]), "3": hint(["2"], ["z"]), "4": hint([], ["x"])}
        code, out, g, b = self.run_apply(rows, plan)
        w = self.written(g)
        self.assertEqual([w[t]["parallel_group"] for t in "123"], sorted({w[t]["parallel_group"] for t in "123"}))
        self.assertNotEqual(w["1"]["parallel_group"], w["4"]["parallel_group"])
        self.assertEqual(len({w[t]["parallel_group"] for t in "123"}), 3)

    def test_a_dependency_outside_stage_0_and_1_does_not_hold_a_ticket_back(self):
        rows = {"10": row(1, "P1"), "20": row(2, "P1"), "30": row(5, "P1")}
        code, out, g, b = self.run_apply(rows, {"10": hint(["20", "30"])})
        self.assertEqual(code, 0, out)      # already in build or merged: the dependency is kept in depends_on, never waited for
        self.assertEqual(self.written(g)["10"]["depends_on"], ["20", "30"])
        self.assertEqual(self.written(g)["10"]["parallel_group"], 1)

    def test_a_dependency_on_a_ticket_with_no_row_is_not_checked(self):
        code, out, g, b = self.run_apply({"10": row(1)}, {"10": hint(["999"])})
        self.assertEqual(code, 2)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")]), 1, out)
        self.assertEqual(g.calls, [])


class Ap8NoLedgerRows(Base):
    def test_plan_output_holds_no_ledger_rows(self):
        rows = {"10": row(1, "P1"), "20": row(0, "P0"), "30": row(1, "P2")}
        k, g, b = ledger(rows)
        b.d["30"] = (b"{" + SENTINELS[0].encode() + b" not json", 9)      # a bad row must not be echoed either
        code, out, g, b = self.run_tool(None, {t: hint(["20"] if t == "10" else [], ["a.py"] if t != "20" else []) for t in rows}, kv=(k, g, b))
        code2, out2, g2, b2 = self.run_apply(rows, {t: hint() for t in rows})
        for lines in (out, out2):
            blob = "\n".join(lines)
            for s in SENTINELS:
                self.assertNotIn(s, blob)
            for ln in lines:
                self.assertNotIn("\n", ln)
                self.assertFalse(ln.lstrip().startswith(("{", "[")), ln)
                self.assertNotIn('"stage"', ln)
                self.assertNotIn("'stage'", ln)
            self.assertTrue(SUMMARY.match(lines[-1]), lines)
        raw = slurp(self.log_path()).decode()
        for s in SENTINELS:
            self.assertNotIn(s, raw)
        for e in self.log_entries():
            self.assertEqual(sorted(e), ["mode", "rc", "summary", "ts"])
            self.assertIsInstance(e["summary"], str)
            self.assertTrue(e["summary"].startswith("plan-tick "))

    def test_plan_file_holding_ledger_rows_is_refused(self):
        rowlike = [{"stage": 1, "p": "P1", "title": "t"}, {"depends_on": [], "files_likely": [], "stage": 1},
                   {"depends_on": [], "files_likely": [], "title": "x"}, {"depends_on": [], "files_likely": [], "owner": "x"},
                   {"depends_on": [], "files_likely": [], "rank": 3}, {"depends_on": [], "files_likely": [], "p": "P0"},
                   {"depends_on": [], "files_likely": [], "extra": 1}]
        for entry in rowlike:
            rows = {"10": row(1), "20": row(1)}
            code, out, g, b = self.run_apply(rows, {"10": entry, "20": hint()})
            self.assertEqual(code, 2, repr(entry))
            self.assertTrue(out[0].startswith("REFUSED: plan file"), (entry, out))
            self.assertEqual(g.calls, [], repr(entry))      # the whole plan file is refused, no row is written
            self.assertEqual(len(out), 1, repr(entry))
        # a whole ledger dump as the plan file
        code, out, g, b = self.run_apply({"10": row(1)}, {"rows": {"10": row(1)}, "10": hint()})
        self.assertEqual(code, 2)
        self.assertTrue(out[0].startswith("REFUSED: plan file"), out)
        self.assertEqual(g.calls, [])

    def test_plan_file_that_is_a_symlink_or_fifo_is_refused(self):
        real = os.path.join(self.dir, "real.json")
        with open(real, "w") as f:
            json.dump({"10": hint()}, f)
        os.symlink(real, self.plan)
        code, out, g, b = self.run_apply({"10": row(1)}, None)
        self.assertEqual((code, g.calls), (2, []))
        os.unlink(self.plan)
        os.mkfifo(self.plan)
        signal.alarm(10)
        try:
            code, out, g, b = self.run_apply({"10": row(1)}, None)
        finally:
            signal.alarm(0)
        self.assertEqual((code, g.calls), (2, []))


class Tower(unittest.TestCase):
    def test_the_tool_has_no_live_kv_path_in_these_tests(self):
        k, g, b = ledger({"10": row(1)})
        self.assertIs(k.guard, g)      # every test above hands the tool a fake ledger: main never opens kv_ledger.open_live when one is given
        self.assertTrue(hasattr(tool(), "main"))


if __name__ == "__main__":
    unittest.main()
