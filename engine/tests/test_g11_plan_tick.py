"""Row 2046 (G11): tools/plan_tick.py, the headless /plan step: build order, parallel groups, dependencies, files likely touched.
The guard and the bucket are fakes (as in test_g11_pickup_p_rank.py): no live KV, no tower, no Dum-E. No test is skipped.

Interface these tests pin. Part A: the 8 named AP tests; part B (test_g11_plan_tick_more.py): the hostile and duplicate cases.

Interface:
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


    def test_huge_digit_key_is_one_row_not_a_crash(self):
        big = "9" * 5000      # int() refuses 4,300+ digits
        k, g, b = ledger({"10": row(1, "P1"), big: row(1, "P1"), "30": row(1, "P2")})
        code, out, g, b = self.run_tool(None, {"10": hint(), "30": hint()}, kv=(k, g, b))
        self.assertFalse([x for x in out if "ValueError" in x or "did not run" in x], out)
        self.assertEqual(g.calls, [])
        self.assertTrue(SUMMARY.match(out[-1]), out[-1])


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


class ReaderFixTagAndKey(Base):
    """Reader fix: a malformed plan= tag is never clean; ticket_key takes ASCII [0-9]+ only."""
    SHA_A = "a" * 64
    SHA_B = "b" * 64

    def clean_for(self, summary_a, sha):
        lines = [json.dumps({"mode": "dry", "rc": 0, "summary": summary_a, "ts": "t"})] * 3
        self.put_log(lines)
        return tool().clean_dry_runs(self.log_path(), sha)

    def test_malformed_plan_tag_is_not_clean(self):
        for summ in ("x plan=%s junk" % self.SHA_A, "x plan=%s\n" % self.SHA_A,
                     "x plan=%s" % self.SHA_A.upper(), "x plan=%s" % self.SHA_A[:-1],
                     "x plan=", "x plan=%s " % self.SHA_A):
            self.assertFalse(self.clean_for(summ, self.SHA_B), summ)
            self.assertFalse(self.clean_for(summ, self.SHA_A), summ)

    def test_good_tag_and_legacy_line_still_clean(self):
        self.assertTrue(self.clean_for("x plan=%s" % self.SHA_A, self.SHA_A))
        self.assertFalse(self.clean_for("x plan=%s" % self.SHA_A, self.SHA_B))
        self.assertTrue(self.clean_for("plan-tick dry ok", self.SHA_B))

    def test_ticket_key_ascii_digits_only(self):
        key = tool().ticket_key
        self.assertEqual(key("007"), (1, "7", "007"))
        self.assertEqual(key("0"), (0, "", "0"))
        for bad in ("\u0661\u0662", "\u00b2", "1\n", "+1", " 1", "1_0", "", "-1", "1.0"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                key(bad)


if __name__ == "__main__":
    unittest.main()
