"""Row 2309: tools/entered_stage2_backfill.py plans (dry, the default) and applies the one-time `entered` backfill of stage 2 KV rows that have no valid `entered`.
The time of a row is the `ts` of the latest ENGINE_EVENTS stage event of that row, only when that event moved the row INTO its current stage (stage_events.read_events shape). No event, or a bad time = NOT CHECKED, never a guess.
apply sends ONE request per row, op ledger.entered, payload exactly {entered, if_rev}, through the injected sender (the Dum-E queue). Fake KV bucket and a stub sender: no NATS, no queue, no file outside this process."""
import asyncio, io, json, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import kv_ledger, sweep_runner  # noqa: E402
import entered_stage2_backfill as eb  # noqa: E402

NOW = 1796700000


class Entry:
    def __init__(self, value, revision): self.value, self.revision = value, revision


class Bucket:
    def __init__(self, rows):
        self.d = {str(k): (json.dumps(v).encode(), 1) for k, v in rows.items()}; self.updates = []
    async def get(self, k):
        if str(k) not in self.d: raise KeyError(k)
        return Entry(*self.d[str(k)])
    def bump(self, k, **ch):
        v, r = self.d[str(k)]; self.d[str(k)] = (json.dumps(dict(json.loads(v), **ch)).encode(), r + 1)
    def row(self, k): return json.loads(self.d[str(k)][0])
    def rev(self, k): return self.d[str(k)][1]


class Sender:
    """stands in for the Dum-E queue: records every request and applies ledger.entered to the fake bucket with the if_rev compare-and-set (the tower op's rule)"""
    def __init__(self, bucket=None): self.bucket, self.requests = bucket, []
    def __call__(self, op, row, payload, key, by, reason):
        self.requests.append(dict(op=op, row=row, payload=payload, key=key, by=by, reason=reason))
        b = self.bucket
        if b is not None and op == "ledger.entered":
            v, r = b.d[str(row)]; d = json.loads(v)
            if payload["if_rev"] == r and not (isinstance(d.get("entered"), int) and not isinstance(d.get("entered"), bool)):
                b.d[str(row)] = (json.dumps(dict(d, entered=payload["entered"])).encode(), r + 1); b.updates.append(str(row))


def row(n, **k):
    d = dict(row=n, stage=2, stage_numbering=2, sub_state="build", owner="parker"); d.update(k); return d


def ev(ticket, to=2, ts=NOW - 3600, rev=5, frm=1):
    return {"ticket": str(ticket), "from": frm, "to": to, "ts": ts, "actor": "parker", "role": None, "basis": "ledger write rev %s" % rev, "pr": None, "source_rev": rev}


def ledger(rows, sender=None):
    b = Bucket(rows); k = kv_ledger.KVLedger(b, None, by="entered-backfill", stage_sender=sender, clock=lambda: NOW, horizon=lambda: NOW + 60)
    k.bucket = b; return k


class Backfill(unittest.TestCase):
    def three(self):
        rows = {"101": row(101), "102": row(102), "103": row(103, sub_state="rework")}
        evs = [ev(101, ts=NOW - 7200, rev=3), ev(102, ts=NOW - 5000, rev=4), ev(103, ts=NOW - 100, rev=9), ev(101, to=3, ts=NOW - 90, rev=8, frm=2)]
        return rows, evs

    def test_the_dry_plan_names_each_row_and_writes_nothing(self):
        rows, evs = self.three(); k = ledger(rows, Sender()); revs = {t: 1 for t in rows}
        p = eb.plan(rows, evs, NOW, revs)
        self.assertEqual([(e["ticket"], e["stage"], e["entered"]) for e in p], [("101", 2, None), ("102", 2, NOW - 5000), ("103", 2, NOW - 100)])
        out = eb.lines(p)
        self.assertEqual(len(out), 3); self.assertIn("102", out[1]); self.assertIn(str(NOW - 5000), out[1]); self.assertIn("source_rev 4", out[1])
        self.assertEqual((k.stage_sender.requests, k.bucket.updates), ([], []))
        buf = io.StringIO(); rc = eb.main(["--rows-file", "x"], source=lambda a: (rows, revs, evs, k), out=buf.write)
        self.assertEqual((rc, k.stage_sender.requests), (2, []))      # 101's latest event moved it to 3: NOT CHECKED, so rc 2; nothing sent
        self.assertEqual(buf.getvalue().count("NOT CHECKED"), 1)

    def test_a_row_with_no_stage_event_is_not_checked(self):
        rows = {"201": row(201), "202": row(202)}; p = eb.plan(rows, [ev(202)], NOW)
        got = {e["ticket"]: e for e in p}
        self.assertIsNone(got["201"]["entered"]); self.assertIn("no stage event", got["201"]["nc"]); self.assertEqual(got["202"]["entered"], NOW - 3600)
        self.assertEqual(eb.plan(rows, [], NOW)[0]["nc"][:11], "no stage ev")      # an empty log is NOT CHECKED, never "now"
        self.assertEqual(eb.plan(rows, None, NOW)[0]["entered"], None)
        k = ledger(rows, Sender(None)); res = eb.apply(p, k, now=NOW)
        self.assertEqual([r["ticket"] for r in res if r["sent"]], ["202"]); self.assertEqual(len(k.stage_sender.requests), 1)

    def test_bad_event_times_are_not_checked(self):
        for bad in (True, 1.5, 0, -5, NOW + 1, 10 ** 11, "7", None, [1]):
            p = eb.plan({"1": row(1)}, [ev(1, ts=bad)], NOW)
            self.assertEqual((len(p), p[0]["entered"]), (1, None), bad); self.assertIn("time", p[0]["nc"])
        p = eb.plan({"1": row(1)}, ["junk", None, {"ticket": "1"}, ev(1, to="2")], NOW); self.assertIsNone(p[0]["entered"])

    def test_the_latest_event_must_be_the_move_into_the_current_stage(self):
        p = eb.plan({"1": row(1)}, [ev(1, to=2, ts=10, rev=1), ev(1, to=3, ts=20, rev=2, frm=2)], NOW)
        self.assertIsNone(p[0]["entered"]); self.assertIn("latest stage event", p[0]["nc"])
        p = eb.plan({"1": row(1)}, [ev(1, to=2, ts=10, rev=1), ev(1, to=3, ts=20, rev=2, frm=2), ev(1, to=2, ts=30, rev=3, frm=3)], NOW)
        self.assertEqual(p[0]["entered"], 30)

    def test_hostile_entered_values_count_as_missing_and_are_planned(self):
        for bad in (True, 1.5, -1, NOW + 5, "7", 10 ** 11, None):
            p = eb.plan({"1": row(1, entered=bad)}, [ev(1)], NOW); self.assertEqual((len(p), p[0]["entered"]), (1, NOW - 3600), bad)
        for good in (0, 5, NOW - 1, NOW):
            self.assertEqual(eb.plan({"1": row(1, entered=good)}, [ev(1)], NOW), [], good)

    def test_only_stage_2_rows_are_planned(self):
        rows = {"1": row(1, stage=3), "2": row(2, stage=2, stage_numbering=1), "3": row(3, stage=True), "4": row(4)}
        self.assertEqual([e["ticket"] for e in eb.plan(rows, [ev(1, to=3), ev(4)], NOW)], ["4"])
        self.assertEqual(eb.plan({"5": "junk"}, [], NOW)[0]["nc"][:3], "row")

    def test_apply_sets_only_a_missing_entered_with_compare_and_set(self):
        rows, evs = self.three(); evs = [e for e in evs if e["to"] == 2]; b = Bucket(rows); s = Sender(b)
        k = kv_ledger.KVLedger(b, None, by="entered-backfill", stage_sender=s, clock=lambda: NOW)
        p = eb.plan(rows, evs, NOW, {"101": 1, "102": 1, "103": 1})
        b.bump("102", hold="x")      # row 102 changed since the plan
        res = eb.apply(p, k, now=NOW)
        self.assertEqual({r["ticket"]: r["sent"] for r in res}, {"101": True, "102": False, "103": True})
        self.assertIn("NOT CHECKED", [r for r in res if r["ticket"] == "102"][0]["why"])
        self.assertEqual([(q["op"], q["row"]) for q in s.requests], [("ledger.entered", "101"), ("ledger.entered", "103")])
        for q in s.requests:
            self.assertEqual(set(q["payload"]), {"entered", "if_rev"}); self.assertEqual(q["payload"]["if_rev"], 1); self.assertTrue(q["reason"].strip()); self.assertEqual(q["key"], "tick-entered_backfill-%s-1" % q["row"])
        self.assertEqual(b.row(101)["entered"], NOW - 7200); self.assertEqual(b.row(103)["entered"], NOW - 100); self.assertNotIn("entered", b.row(102))
        self.assertEqual((b.row(101)["stage"], b.row(103)["sub_state"]), (2, "rework"))

    def test_the_row_is_read_again_just_before_each_send(self):
        rows = {"1": row(1), "2": row(2)}; b = Bucket(rows); s = Sender(b)
        k = kv_ledger.KVLedger(b, None, by="entered-backfill", clock=lambda: NOW)
        def sender(op, r, payload, key, by, reason):
            if r == "1": b.bump("2", hold="x")      # row 2 changes while row 1 is sent
            return s(op, r, payload, key, by, reason)
        p = eb.plan(rows, [ev(1), ev(2)], NOW, {"1": 1, "2": 1}); res = eb.apply(p, k, sender, now=NOW)
        self.assertEqual({r["ticket"]: r["sent"] for r in res}, {"1": True, "2": False}); self.assertNotIn("entered", b.row(2))

    def test_a_row_with_entered_is_untouched_and_a_second_run_writes_nothing(self):
        rows = {"1": row(1, entered=77), "2": row(2), "3": row(3)}; b = Bucket(rows); s = Sender(b)
        k = kv_ledger.KVLedger(b, None, by="entered-backfill", stage_sender=s, clock=lambda: NOW)
        evs = [ev(1), ev(2), ev(3)]
        p1 = eb.plan(rows, evs, NOW); self.assertEqual([e["ticket"] for e in p1], ["2", "3"])
        eb.apply(p1, k, now=NOW); self.assertEqual((len(s.requests), b.row(1)["entered"]), (2, 77))
        rows2 = {t: b.row(t) for t in rows}; p2 = eb.plan(rows2, evs, NOW); self.assertEqual(p2, [])
        self.assertEqual(eb.apply(p2, k, now=NOW), []); self.assertEqual(len(s.requests), 2)
        self.assertEqual(eb.apply(p1, k, now=NOW) and len(s.requests), 2)      # the OLD plan again: every row now has entered, 0 sent
        self.assertEqual(sorted(b.updates), ["2", "3"])

    def test_no_sender_is_queue_unreachable_and_nothing_is_written(self):
        rows = {"1": row(1)}; k = ledger(rows); p = eb.plan(rows, [ev(1)], NOW)
        with self.assertRaises(kv_ledger.QueueUnreachable): eb.apply(p, k, now=NOW)
        self.assertEqual(k.bucket.updates, [])
        buf = io.StringIO(); rc = eb.main(["--apply"], source=lambda a: (rows, {"1": 1}, [ev(1)], k), out=buf.write)
        self.assertEqual(rc, 2); self.assertIn("Dum-E queue not reachable", buf.getvalue()); self.assertEqual(k.bucket.updates, [])

    def test_the_cli_is_dry_by_default_and_apply_needs_the_flag(self):
        rows = {"1": row(1)}; s = Sender(); k = ledger(rows, s); src = lambda a: (rows, {"1": 1}, [ev(1)], k)  # noqa: E731
        buf = io.StringIO(); self.assertEqual(eb.main([], source=src, out=buf.write), 0); self.assertEqual(s.requests, []); self.assertIn("DRY", buf.getvalue())
        buf = io.StringIO(); self.assertEqual(eb.main(["--apply"], source=src, out=buf.write), 0); self.assertEqual([q["op"] for q in s.requests], ["ledger.entered"])
        h = eb.parser().format_help(); self.assertIn("apply is Jarvis's word", h)

    def test_the_tool_never_writes_the_kv_or_uses_ledger_correct(self):
        import ast
        with open(os.path.join(ROOT, "tools", "entered_stage2_backfill.py")) as f: tree = ast.parse(f.read())
        for n in ast.walk(tree):      # the code, not the docstrings
            if isinstance(n, (ast.Module, ast.FunctionDef)) and ast.get_docstring(n): n.body = n.body[1:]
        src = ast.dump(tree)
        for bad in ("guard", "update", "correct", "send_stage", "'w'", "ledger.py"): self.assertNotIn(bad, src, bad)

    def test_the_existing_entered_rules_are_unchanged(self):
        self.assertEqual(kv_ledger.MOVE_FIELDS, ("entry_head", "rework_job", "merge_failed_seen", "back_move_key", "stopped", "qa_assignee"))
        for v, why in ((None, True), (5, False), (True, True), (-1, True), (1.5, True), (NOW + 1, True), (10 ** 11, True)):
            self.assertEqual(sweep_runner.entered_why(v, NOW) is not None, why, v)


if __name__ == "__main__":
    unittest.main()
