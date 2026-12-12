"""Row 2276: tick stage writes go through the Dum-E queue, never through guard.write in the tick's process.
Fakes only: a fake queue sender (records requests), a fake guard (counts writes), the fake KV bucket of kvfake_merge. No real network, no NATS, no cron, no say.sh, no live outbox, no ~/wo/state; the live ledger-fixes.log is never read.
LIMIT: the tower op that takes stage, sub_state, fields and if_rev does not exist yet (Depends on of the ticket); this tests the repo side only."""
import asyncio
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import back_move as bm, cutover, kv_ledger, merge_event as me, seed_stage, stage_queue  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
import exit_tick_kv  # noqa: E402
import merge_failed_tick as mft  # noqa: E402
import merged_to_5 as m5  # noqa: E402
import pickup_path as pp  # noqa: E402
import reentry_tick  # noqa: E402
import rework_tick as rt  # noqa: E402
import stage_renumber as sr  # noqa: E402
import test_g11_release_apply as ra  # noqa: E402
from tests.test_g11_merge_failed_tick import ev as mf_ev, row4 as mf_row4, tick as mf_tick  # noqa: E402
from tests.test_defect_2192 import facts as rw_facts, row4r  # noqa: E402

QU = kv_ledger.QUEUE_UNREACHABLE
HEAD40 = "a" * 40


class CountGuard:
    """A fake guard: every write is counted (a tick must make 0)."""
    def __init__(self):
        self.writes = []

    async def write(self, b, key, new, **kw):
        self.writes.append((key, new, kw))
        return 99


def led(rows, sender):
    """A real KVLedger over the fake bucket with a counting guard and the given sender."""
    k = fk.kvl(rows)
    k.guard, k.stage_sender = CountGuard(), sender
    k.close = lambda: None
    return k


def row(stage, **kw):
    return dict({"row": 1, "stage": stage, "stage_numbering": 2, "title": "t", "owner": "o"}, **kw)


# ---- the 12 sites: each driver runs ONE stage change of its tool on a real KVLedger with the given sender; returns (ledger, lines, raised) ----
def site_pickup(sender):
    k = led({"1": row(0, ready_hash=HEAD40)}, sender)
    with mock.patch.object(pp, "kv_run", side_effect=lambda *a, **kw: a[12]("1", 1, "pickup-path", "why")):      # the default mover lambda of pickup_path.run_kv
        r = pp.run_kv(k, ["1"], HEAD40, "q", {}, gate_writer=None)
    return k, [], r


def site_exit(sender):
    k = led({"1": row(2)}, sender)
    w = exit_tick_kv.kv_writer(k, {"1": k.get("1")[1]}, lambda item: None)
    w({"ticket": "1", "event": {"head": HEAD40, "result": "pass"}, "job": None})
    return k, [], None


def site_rework(sender):
    k = led({"1": row4r(**{"row": 1})}, sender)
    with tempfile.TemporaryDirectory() as d:
        rep = rt.run_kv(k, {"1": rw_facts()}, now=1796000000, apply=True, outbox=os.path.join(d, "o.sqlite"))
    return k, [x["why"] for x in rep["not_checked"]], rep


def site_release(sender):
    b = ra.Base()
    b.setUp()
    try:
        b.kvl({"1": ra.row(5)})
        b.live.stage_sender = sender
        rc, out, err = b.apply()
        return b.live, list(out) + [err], b.guard.writes, rc
    finally:
        b.doCleanups()


def site_merge_failed(sender):
    k = led({"1": mf_row4()}, sender)
    rc, lines = mf_tick(k, [mf_ev()], "--apply")
    return k, lines, rc


def site_reentry(sender):
    k = led({"7": {"row": 1, "stage": 1, "stage_numbering": 2, "owner": "cap", "stopped": {"at": 1000, "reason": "r", "by": "b"}}}, sender)
    with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value={"result": "pass", "failing": []}):
        code, out = reentry_tick.run_kv(k, ["7"], {"7": {"claim": {"owners": ["cap"]}}}, "cap", 0, 10, apply=True)
    return k, out.get("not_checked", []), code


def site_back_move(sender):
    k = led({"1": row(2, pr=7)}, sender)
    code, lines = bm.run_kv(k, "1", "1", apply=True)
    return k, lines, code


def site_seed(sender):
    k = led({"1": row(0)}, sender)
    items = seed_stage.load_items([{"type": "Issue", "status": "2 Build", "content": {"repository": seed_stage.PLAN_REPO, "number": 1}}])
    code, out = seed_stage.run_kv(k, items, apply=True)
    return k, [t[1] for t in out["not_checked"]], code


def site_cutover(sender):
    k = led({"1": row(2)}, sender)
    code, lines = cutover.run_kv(k, [{"ticket": "1", "title": "a"}], apply=True)
    return k, lines, code


NEW = row(4, sub_state="ready_to_merge", pr=7, gh_state={"pr": 7, "head_sha": HEAD40})


def site_merge_event(sender):
    k = led({"1": row(2, pr=7)}, sender)
    new = dict(k.get("1")[0], stage=5, gh_state={"pr_state": "merged", "head_sha": HEAD40}, merge_event={"pr": 7, "merged_at": "x", "sha": "b" * 40})
    env = {"ticket": "1", "event": {"pr": 7, "sha": "b" * 40}}
    with mock.patch.object(me, "kv_plan", return_value=(new, [])):
        r = me.kv_writer(k, rules={})(env)
    return k, [], r


def site_renumber(sender):
    k = led({"20": {"stage": 7, "pr": 5, "title": "m"}}, sender)
    lines = []
    code, written, skipped = sr.apply_rows(k, k.rows(), out=lines.append)
    return k, lines, code


def site_renumber_back(sender):
    k = led({"20": {"stage": 5, "stage_numbering": 2, "pr": 5, "title": "m"}}, sender)
    lines = []
    with mock.patch.object(sr, "logged_moves", return_value={"20": {"stage": (7, 5), "stage_numbering": (None, 2)}}):
        code, written, skipped = sr.back_rows(k, "unused.log", out=lines.append)
    return k, lines, code


SITES = {
    "pickup_path.py:default mover": site_pickup, "exit_tick_kv.py": site_exit, "rework_tick.py:write": site_rework, "release_tick.py:move_event": site_release,
    "merge_failed_tick.py": site_merge_failed, "reentry_tick.py": site_reentry, "back_move.py": site_back_move, "seed_stage.py": site_seed, "cutover.py": site_cutover,
    "merge_event.py:kv_writer": site_merge_event, "stage_renumber.py:apply_rows": site_renumber, "stage_renumber.py:back_rows": site_renumber_back,
}


def guard_writes(res, k):
    """the guard write count of a site run (release has its own guard)"""
    return len(res[2]) if isinstance(res, tuple) and len(res) == 4 else len(k.guard.writes)


class StageViaDume(unittest.TestCase):
    # AP1
    def test_move_apply_sends_one_op_and_apply_false_is_unchanged(self):
        rec = FakeStageSender()
        k = led({"1": row(2)}, rec)
        dry = k.move("1", "3", "cmd", "why")
        self.assertEqual((dry["applied"], dry["rev"], len(rec.requests), len(k.guard.writes)), (False, None, 0, 0))
        res = k.move("1", "3", "cmd", "why", apply=True)
        self.assertEqual((res["applied"], res["rev"], res["frm"], res["to"]), (True, None, 2, 3))
        self.assertEqual((len(rec.requests), len(k.guard.writes)), (1, 0))
        q = rec.requests[0]
        self.assertEqual((q["op"], set(q["payload"]), q["payload"]["stage"], q["payload"]["sub_state"], q["payload"]["if_rev"]), ("ledger.correct", {"stage", "sub_state", "fields", "if_rev"}, 3, "qa", k.get("1")[1]))
        self.assertTrue(q["key"].startswith("tick-"))
        self.assertEqual(set(q["payload"]["fields"]), {"entered"})      # the move's time travels in fields (row 2207)
        k2 = led({"1": row(2)}, None)
        with self.assertRaises(kv_ledger.NotChecked) as c:
            k2.move("1", "3", "cmd", "why", apply=True)
        self.assertEqual((str(c.exception), len(k2.guard.writes)), (QU, 0))
        self.assertEqual(k2.move("1", "3", "cmd", "why")["applied"], False)      # no sender and not applying: unchanged
        self.assertEqual(k2.get("1")[0]["stage"], 2)

    # AP2
    def test_no_tick_file_calls_guard_write_for_a_stage(self):
        files = ["tools/pickup_path.py", "tools/exit_tick_kv.py", "tools/rework_tick.py", "tools/release_tick.py", "tools/merge_failed_tick.py", "tools/reentry_tick.py", "tools/stage_renumber.py",
                 "tools/merged_to_5.py", "engine/bifrost/back_move.py", "engine/bifrost/seed_stage.py", "engine/bifrost/cutover.py", "engine/bifrost/merge_event.py", "engine/bifrost/kv_ledger.py"]
        self.assertEqual(len(files), 13)
        hits = {}
        for f in files:
            src = Path(ROOT, f).read_text()
            if f.endswith("merge_event.py"):      # the non-stage writers stay: backfill_apply (the merge_event marker) and kv_done_check_writer (done_check): read without them
                for fn in ("backfill_apply", "kv_done_check_writer"):
                    src = re.sub(r"\ndef %s\(.*?(?=\ndef |\Z)" % fn, "\n", src, flags=re.S)
            if f.endswith("kv_ledger.py"):      # the move body only (set_p_rank is another row)
                src = src.split("    def move(", 1)[1].split("\n    def ", 1)[0]
            code = "\n".join(re.sub(r"#.*", "", ln) for ln in src.splitlines())      # comments are not calls
            code = re.sub(r'""".*?"""', "", code, flags=re.S)      # nor are docstrings
            hits[f] = len(re.findall(r"guard\.write\(", code)) + len(re.findall(r"\.move\([^)]*\)", code)) * 0
        self.assertEqual({f: n for f, n in hits.items() if n}, {})
        self.assertIn("def backfill_apply", Path(ROOT, "engine/bifrost/merge_event.py").read_text())      # the exclusion names a function that exists

    # AP3
    def test_each_of_the_12_sites_sends_one_request_and_never_writes(self):
        keys = []
        for name, drive in SITES.items():
            rec = FakeStageSender()
            res = drive(rec)
            k = res[0]
            self.assertEqual(len(rec.requests), 1, name)
            self.assertEqual(guard_writes(res, k), 0, name)
            q = rec.requests[0]
            self.assertEqual(q["op"], "ledger.correct", name)
            self.assertTrue(q["reason"].strip(), name)
            self.assertRegex(q["key"], stage_queue.KEY_SHAPE.pattern, name)
            keys.append(q["key"])
        self.assertEqual(len(SITES), 12)
        self.assertEqual(len(set(keys)), 12, keys)

    # AP4
    def test_unreachable_queue_prints_one_line_exit_2_and_never_falls_back(self):
        for name, drive in SITES.items():
            raising = FakeStageSender(raises=kv_ledger.QueueUnreachable())
            try:
                res = drive(raising)
                raised = None
            except kv_ledger.NotChecked as e:      # the sites that let the NotChecked out
                res, raised = None, e
            except exit_tick_kv.KvStop as e:      # exit_tick_kv turns NotChecked into KvStop(text without the NOT CHECKED prefix); its main prints the prefix
                res, raised = None, kv_ledger.NotChecked("NOT CHECKED: " + str(e))
            if res is not None:
                k = res[0]
                self.assertEqual(guard_writes(res, k), 0, name)
                texts = res[1] if isinstance(res[1], list) else []
                self.assertEqual(sum(str(t).count(QU) for t in texts), 1, (name, texts))      # the line is said 1 time per run, a second ticket of the same run does not say it again
                self.assertNotIn("Traceback", "\n".join(map(str, texts)))
            else:
                self.assertEqual(str(raised), QU, name)
            self.assertEqual(raising.requests, [], name)
        self.assertEqual(QU, "NOT CHECKED: Dum-E queue not reachable, nothing written")

    def test_unreachable_queue_exits_2_through_main_of_three_tools(self):
        # merge_failed_tick.main
        k = led({"1": mf_row4()}, FakeStageSender(raises=kv_ledger.QueueUnreachable()))
        rc, lines = mf_tick(k, [mf_ev()], "--apply")
        self.assertEqual(rc, 2)
        self.assertEqual(sum(QU in x for x in lines), 1, lines)
        self.assertEqual(len(k.guard.writes), 0)
        # merged_to_5.main (the writer raises NotChecked, main prints it and exits 2)
        k = led({"1": row(2, pr=7)}, FakeStageSender(raises=kv_ledger.QueueUnreachable()))
        w = me.kv_writer(k, rules={})
        new = dict(k.get("1")[0], stage=5)
        buf = io.StringIO()
        with mock.patch.object(me, "kv_plan", return_value=(new, [])), mock.patch.object(m5, "run", side_effect=lambda *a, **kw: a[2]({"ticket": "1", "event": {"pr": 7, "sha": "b" * 40}})), \
                mock.patch.object(m5, "_load_prs", return_value=({}, 0, 0)), contextlib.redirect_stdout(buf), tempfile.TemporaryDirectory() as d:
            rc = m5.main(["--kv", "--prs", os.path.join(d, "x"), "--apply"], opener=lambda by: k)
        self.assertEqual((rc, buf.getvalue().splitlines()), (2, [QU]))
        self.assertEqual(len(k.guard.writes), 0)
        # stage_renumber.main (injected kvl)
        k = led({"20": {"stage": 7, "pr": 5, "title": "m"}}, FakeStageSender(raises=kv_ledger.QueueUnreachable()))
        lines = []
        code, written, skipped = sr.apply_rows(k, k.rows(), out=lines.append)
        self.assertEqual((code, lines, len(k.guard.writes)), (2, [QU], 0))

    # AP5
    def test_merge_refusals_send_no_op_and_a_good_row_sends_one(self):
        good = {"state": "MERGED", "head_sha": HEAD40, "merged_at": "2026-12-01T10:00:00Z", "merge_sha": "b" * 40, "repo": "insyncalan/bifrost-2.0", "checks": [["Bifrost CI", "success", 1], ["Scan", "success", 2]]}
        from tests.test_defect_2198 import krow_ck, feed_of
        cases = {"no PR": (krow_ck(pr=None), {"7": good}), "head differs": (krow_ck(head="d" * 40), {"7": good}), "not takeable": (krow_ck(stage=1), {"7": good})}
        for name, (r, prs) in cases.items():
            rec = FakeStageSender()
            k = led({"1": r}, rec)
            with tempfile.TemporaryDirectory() as d:
                pf = os.path.join(d, "prs.json")
                Path(pf).write_text(json.dumps(feed_of(prs)))
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = m5.main(["--kv", "--prs", pf, "--apply"], opener=lambda by: k)
            self.assertEqual((len(rec.requests), len(k.guard.writes), k.get("1")[0]["stage"]), (0, 0, r["stage"]), (name, rc, buf.getvalue()))
            if name != "not takeable":      # a stage 1 row is not a candidate of the tool at all: no line, no op
                self.assertIn("refused", buf.getvalue(), name)
        rec = FakeStageSender()
        k = led({"1": krow_ck()}, rec)
        rows = k.rows()
        new = dict(rows["1"], stage=5)
        with mock.patch.object(me, "kv_plan", return_value=(new, [])):
            me.kv_writer(k, rules={})({"ticket": "1", "event": {"pr": 7, "sha": "b" * 40}})
        self.assertEqual(len(rec.requests), 1)

    # AP6
    def test_key_is_cmd_row_and_read_revision_never_none(self):
        keys = []
        for name, drive in SITES.items():
            for with_rev in (True, False):      # with: the site as it is; without: every move() call has its if_rev dropped
                rec = FakeStageSender()
                real = kv_ledger.KVLedger.move
                drop = lambda self, *a, **kw: real(self, *a, **{k: v for k, v in kw.items() if k != "if_rev"})      # noqa: E731
                with mock.patch.object(kv_ledger.KVLedger, "move", drop if not with_rev else real):
                    drive(rec)
                self.assertEqual(len(rec.requests), 1, (name, with_rev))
                keys.append(rec.requests[0]["key"])
        self.assertEqual(len(keys), 24)
        self.assertTrue(all(re.fullmatch(r"tick-[A-Za-z0-9_.:-]{1,60}-[0-9]+-[0-9]+", x) for x in keys), keys)
        self.assertFalse(any(x.endswith("None") for x in keys))
        rec = FakeStageSender()
        k = led({"1": row(2)}, rec)
        k.move("1", "3", "c", "r", apply=True)      # no if_rev given: the key still ends in the int read
        self.assertRegex(rec.requests[0]["key"], r"^tick-c-1-[0-9]+$")
        self.assertEqual(rec.requests[0]["key"], "tick-c-1-%d" % k.get("1")[1])
        # same row, cmd, revision twice = 1 key; revision 5 then 6 = 2 keys
        a, b = stage_queue.make_key("c", "1", 5), stage_queue.make_key("c", "1", 5)
        self.assertEqual(a, b)
        self.assertNotEqual(a, stage_queue.make_key("c", "1", 6))
        for cmd in ("a b c", "x" * 90, "é/ü\n!"):
            key = stage_queue.make_key(cmd, "12", 7)
            self.assertTrue(stage_queue.KEY_OK.match(key) and len(key) <= 120 and "-12-7" in key, key)
        for bad in (None, True, 1.5, "5", -1):
            with self.assertRaises(ValueError):
                stage_queue.make_key("c", "1", bad)
        self.assertEqual(stage_queue.make_key("c", "_test/step1", 5), "tick-c-_test_step1-5")      # the live check's throwaway key, cleaned
        with self.assertRaises(ValueError):
            stage_queue.make_key("  ", "1", 5)

    # AP7
    def test_check_moves_site_uses_a_test_only_sender(self):
        sys.path.insert(0, os.path.join(ROOT, "engine"))
        from live_kv import check_moves as cm

        class Refused(Exception):
            pass

        class RefusingGuard(CountGuard):
            DirectWriteRefused = Refused

            async def write(self, b, key, new, **kw):
                self.writes.append((key, new, kw))
                if not str(kw.get("by", "")).strip():
                    raise Refused("empty by")
                return 99
        g = RefusingGuard()
        base = fk.kvl({cm.KEY: row(2, ready_hash=HEAD40)})
        base.guard = g
        k0 = kv_ledger.KVLedger(base.b, g, by=" ", loop=base.loop, stage_sender=cm.guard_sender(base, g))
        with self.assertRaises(Refused):      # the check still passes: the guard is reached 1 time and refuses
            k0.move(cm.KEY, 1, "check_moves", "live empty by", apply=True)
        self.assertEqual(len(g.writes), 1)
        self.assertRegex(Path(cm.__file__).read_text(), r"k0 = kv_ledger\.KVLedger\(kvl\.b, g, by=\" \", loop=kvl\.loop, stage_sender=guard_sender\(kvl, g\)\)")
        # the same call on a KVLedger with stage_sender=None raises NotChecked(QUEUE_UNREACHABLE), 0 guard.write calls
        g2 = RefusingGuard()
        k1 = kv_ledger.KVLedger(base.b, g2, by=" ", loop=base.loop, stage_sender=None)
        with self.assertRaises(kv_ledger.NotChecked) as c:
            k1.move(cm.KEY, 1, "check_moves", "live empty by", apply=True)
        self.assertEqual((str(c.exception), g2.writes), (QU, []))
        self.assertNotIn("check_moves", Path(HERE, "test_tick_stage_via_dume.py").read_text().split("def test_no_tick_file_calls_guard_write_for_a_stage")[1].split("# AP3")[0].split("files = [")[1].split("]")[0])

    # AP8
    def test_existing_apply_tests_build_their_ledger_with_the_test_sender(self):
        names = ["test_g11_release_apply", "test_g11_merge_failed_tick", "test_defect_2152", "test_g11_reentry_apply", "test_kv_stage_dual_write", "test_g11_reentry_apply_first_fails",
                 "test_defect_2142", "test_defect_2130", "test_defect_2191", "test_g11_release_tick_run", "test_g11_merge_failed_run", "test_g11_merge_failed_replay"]
        self.assertEqual(len(names), 12)
        bare = []
        for n in names:
            src = Path(HERE, n + ".py").read_text()
            for m in re.finditer(r"KVLedger\(", src):
                call = src[m.start():].split("\n", 1)[0]
                if "stage_sender=" not in call:
                    bare.append((n, call[:80]))
        self.assertEqual(bare, [])


if __name__ == "__main__":
    unittest.main()
