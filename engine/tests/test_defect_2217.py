"""Row 2217 (plan N6): MERGE_QUEUED writer (tools/merge_queued_tick.py) and the merge_failed entry (tools/merge_failed_run.py) taking its repo and code folder from arguments. Fake KV under the real KVLedger and guard.write; no gh, no live KV, no crontab."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests.test_g11_merge_failed_tick import HEAD, NOW, ev, kvl, row4  # noqa: E402
import merge_failed_tick as mft  # noqa: E402

REPO = "insyncalan/bifrost-2.0"
OTHER = "insyncalan/other"      # row 2389: insyncalan/clark is an allowed repo now; any repo not on the list is still refused


def mq():
    import merge_queued_tick
    return merge_queued_tick


def run_mod():
    import merge_failed_run
    return merge_failed_run


def pr(n=7, head=HEAD, title="Row 1: x", labels=("queue",), ci="success", **more):
    d = dict(pr=n, head=head, title=title, labels=labels if isinstance(labels, str) else list(labels), ci=ci,
             draft=False, read=dict(sha8=head[:8] if isinstance(head, str) else "", verdict="APPROVE"), engine="success", scan="success")
    d.update(more)
    return d


class Env(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name

    def path(self, name, data=None, raw=None):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(raw if raw is not None else json.dumps(data))
        return p

    def allow(self):
        return self.path("allow", raw="yes\n")

    def tick(self, k, prs, *flags, raw=None):
        f = self.path("prs.json", prs, raw)
        out = []
        rc = mq().main(["--kv", "--prs", f, *flags], opener=lambda by: k, out=out.append, clock=lambda: NOW)
        return rc, out


class Queued(Env):
    def test_a_queued_pr_writes_merge_queued_once(self):
        k = kvl({"1": row4()})
        rc, out = self.tick(k, [pr()], "--apply", "--allow", self.allow())
        self.assertEqual((rc, k.bucket.updates, len(k.guard.calls)), (0, ["1"], 1), out)
        r = k.bucket.row("1")
        self.assertEqual(r["merge_queued"]["pr"], 7)
        self.assertEqual((r["merge_queued"]["head"], r["merge_queued"]["source_id"]), (HEAD, "pr:7:queued:" + HEAD))
        self.assertEqual((r["stage"], r["sub_state"]), (4, "ready_to_merge"))
        import asyncio
        k.loop = asyncio.new_event_loop()
        rc, out = self.tick(k, [pr()], "--apply", "--allow", self.allow())
        self.assertEqual((rc, k.bucket.updates), (0, ["1"]), out)      # the repeat writes 0

    def test_a_failed_batch_writes_merge_failed_and_moves_4_to_4r(self):
        # characterization: already met on main by tools/merge_failed_tick.py (not red-first, see the PR body)
        k = kvl({"1": row4()})
        f = self.path("e.json", [ev(run_id=55)])
        lines = []
        self.assertEqual(mft.main(["--kv", "--events", f, "--apply"], opener=lambda by: k, out=lines.append, clock=lambda: NOW), 0, lines)
        r = k.bucket.row("1")
        self.assertEqual((r["stage"], r["sub_state"], k.bucket.updates), (4, "rework", ["1"]))
        import asyncio
        k.loop = asyncio.new_event_loop()
        self.assertEqual(mft.main(["--kv", "--events", f, "--apply"], opener=lambda by: k, out=lines.append, clock=lambda: NOW), 0)
        self.assertEqual(k.bucket.updates, ["1"])      # the same run id again moves nothing


class Entry(unittest.TestCase):
    def go(self, argv, **kw):
        lines, polls = [], []
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)

        def poll(a, out=print):
            polls.append(a)
            out("poll ok new=0 mapped=0 skipped=0")
            return 0
        rc = run_mod().main(argv + ["--state-dir", d.name], poll=poll, tick=lambda a, out=print: 0, out=lines.append)
        return rc, lines, polls

    def test_the_repo_and_checkout_come_from_arguments_only(self):
        rc, lines, polls = self.go(["--repo", REPO])
        self.assertEqual((rc, len(polls), polls[0][polls[0].index("--repo") + 1]), (0, 1, REPO), lines)
        rc, lines, polls = self.go(["--repo", OTHER])
        self.assertEqual((rc, polls), (1, []), lines)      # refused before any read
        self.assertTrue(lines and lines[0].startswith("REFUSED"), lines)
        out = []
        self.assertEqual(run_mod().main(["--print-cron", "--repo", REPO, "--state-dir", "/s", "--repo-dir", "/main/co"], out=out.append), 0)
        self.assertEqual(len(out), 2)
        self.assertIn(" /main/co/tools/merge_failed_run.py ", out[1])
        self.assertNotIn(os.path.dirname(os.path.dirname(os.path.abspath(run_mod().__file__))), out[1].replace("/main/co", ""))
        out = []      # no --repo-dir: the line would take the folder of the running file, which may be an old checkout: refused
        self.assertEqual(run_mod().main(["--print-cron", "--repo", REPO, "--state-dir", "/s"], out=out.append), 1)
        self.assertTrue(out[0].startswith("REFUSED") and len(out) == 1, out)


class Dry(Env):
    def test_default_is_dry_and_apply_needs_a_regular_allow_file(self):
        link = os.path.join(self.d, "link")
        real = self.allow()
        os.symlink(real, link)
        folder = os.path.join(self.d, "dir")
        os.mkdir(folder)
        empty = self.path("empty", raw="")
        states = [(), ("--apply",), ("--apply", "--allow", link), ("--apply", "--allow", folder), ("--apply", "--allow", empty), ("--apply", "--allow", real)]
        live = 0
        for flags in states:
            k = kvl({"1": row4()})
            rc, out = self.tick(k, [pr()], *flags)
            self.assertEqual(rc, 0, (flags, out))
            if k.bucket.updates:
                live += 1
                self.assertEqual(flags, ("--apply", "--allow", real))
            else:
                self.assertTrue(any(x.startswith("would write MERGE_QUEUED ticket 1 pr 7") for x in out), (flags, out))
                self.assertEqual(k.bucket.row("1"), row4())
        self.assertEqual(live, 1)


class Failed(Env):
    def test_a_failed_write_keeps_the_old_state_and_retries(self):
        k = kvl({"1": row4(), "2": row4(row=2, gh_state={"pr": 8, "head_sha": "d" * 40}, pr=8)})
        prs = [pr(), pr(8, "d" * 40, "Row 2: y")]
        k.bucket.before_update = lambda key: (_ for _ in ()).throw(RuntimeError("guard refused"))
        rc, out = self.tick(k, prs, "--apply", "--allow", self.allow())
        self.assertEqual(rc, 2, out)
        self.assertEqual((k.bucket.row("1"), k.bucket.updates), (row4(), []))
        self.assertTrue(any("NOT CHECKED" in x and "ticket 1" in x for x in out) and any("ticket 2" in x for x in out), out)
        k.bucket.before_update = None
        import asyncio
        k.loop = asyncio.new_event_loop()
        rc, out = self.tick(k, prs, "--apply", "--allow", self.allow())
        self.assertEqual((rc, sorted(k.bucket.updates)), (0, ["1", "2"]), out)      # both tried again


class Hostile(Env):
    def check(self, prs=None, raw=None, rows=None):
        k = kvl(rows or {"1": row4()})
        rc, out = self.tick(k, prs, "--apply", "--allow", self.allow(), raw=raw)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in out) and not any("Traceback" in x for x in out), out)

    def test_hostile_input_is_not_checked_without_a_write(self):
        self.check([pr(title="no ticket here")])
        self.check([pr(head="abc")])
        self.check([pr(labels="queue")])
        self.check([pr(title="Row 1: " + "x" * 100000)])
        self.check(raw="{not json")
        p = self.path("real.json", [pr()])
        os.symlink(p, os.path.join(self.d, "prs-link.json"))
        k = kvl({"1": row4()})
        out = []
        rc = mq().main(["--kv", "--prs", os.path.join(self.d, "prs-link.json"), "--apply", "--allow", self.allow()], opener=lambda by: k, out=out.append, clock=lambda: NOW)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        # the failed side: an event with no run id (no mergefail:<run> source_id) is NOT CHECKED by the entry and never kept; an events file that is a symlink or not json
        for bad in ({k: v for k, v in ev(run_id=55).items() if k != "source_id"}, dict(ev(run_id=55), source_id="mergefail:"), dict(ev(run_id=55), source_id=None)):
            sd = os.path.join(self.d, "norun")
            os.makedirs(sd, exist_ok=True)
            k = kvl({"1": row4()})
            lines = []
            rc = run_mod().main(["--repo", REPO, "--state-dir", sd], poll=lambda a, out=print, b=bad: out(json.dumps(b)) or 0, tick=lambda a, out=print: mft.main(a, opener=lambda n: k, out=out, clock=lambda: NOW), out=lines.append)
            self.assertEqual((rc, k.bucket.updates), (2, []), lines)
            self.assertTrue(any(x.startswith("NOT CHECKED") and "run id" in x for x in lines), lines)
        for mk in ("bad", "link"):
            sd = os.path.join(self.d, "st" + mk)
            os.mkdir(sd)
            evf = os.path.join(sd, "merge-failed-events.json")
            if mk == "bad":
                with open(evf, "w") as fh:
                    fh.write("{nope")
            else:
                os.symlink(self.path("t.json", []), evf)
            lines, polls = [], []
            rc = run_mod().main(["--repo", REPO, "--state-dir", sd], poll=lambda a, out=print: polls.append(a) or 0, tick=lambda a, out=print: 0, out=lines.append)
            self.assertEqual((rc, polls), (2, []), lines)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in lines), lines)


class Gate(Env):
    """PM ruling 07-12 (WO-M51177): the tick re-implements the small gate. Facts, all read from the stored poll entry (the tick never calls GitHub): draft (must be False), read {sha8, verdict} (a READ APPROVE on the first 8 of the exact head), engine and scan (conclusion on that head, only 'success' passes), ci (Tests passed). Any one missing or not met = NOT CHECKED, 0 writes."""
    FACTS = ("draft", "read", "engine", "scan", "ci")

    def one(self, **kw):
        k = kvl({"1": row4()})
        rc, out = self.tick(k, [pr(**kw)], "--apply", "--allow", self.allow())
        return rc, out, k

    def test_all_facts_present_writes_once(self):
        rc, out, k = self.one()
        self.assertEqual((rc, len(k.bucket.updates)), (0, 1), out)

    def test_a_missing_fact_fails_closed(self):
        for f in self.FACTS:
            d = pr()
            del d[f]
            k = kvl({"1": row4()})
            rc, out = self.tick(k, [d], "--apply", "--allow", self.allow())
            self.assertEqual((rc, k.bucket.updates), (2, []), (f, out))
            self.assertTrue(any(x.startswith("NOT CHECKED") and f in x for x in out), (f, out))

    def test_an_unmet_fact_fails_closed(self):
        bad = dict(draft=True, engine="failure", scan="pending", ci="failure",
                   read=dict(sha8="deadbeef", verdict="APPROVE"))
        for f, v in bad.items():
            rc, out, k = self.one(**{f: v})
            self.assertEqual((rc, k.bucket.updates), (2, []), (f, out))
        for v in (dict(sha8=HEAD[:8], verdict="CHANGES"), dict(sha8=HEAD[:8]), "APPROVE", None):
            rc, out, k = self.one(read=v)
            self.assertEqual((rc, k.bucket.updates), (2, []), (v, out))
        for v in ("False", 0, None, "false"):
            rc, out, k = self.one(draft=v)
            self.assertEqual((rc, k.bucket.updates), (2, []), (v, out))

    def test_the_body_names_where_each_fact_is_read_from(self):
        with open(os.path.join(ROOT, "tools", "merge_queued_tick.py")) as fh:
            doc = fh.read().split('"""')[1]
        for word in ("draft", "READ APPROVE", "engine", "scan"):
            self.assertIn(word, doc)


class Mismatch(Env):
    def test_a_wrong_stage_or_head_writes_nothing(self):
        k = kvl({"1": row4(sub_state="rework")})
        rc, out = self.tick(k, [pr()], "--apply", "--allow", self.allow())
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any("stage 4R" in x and "needs stage 4" in x for x in out), out)
        k = kvl({"1": row4()})
        other = "e" * 40
        rc, out = self.tick(k, [pr(head=other)], "--apply", "--allow", self.allow())
        self.assertEqual((rc, k.bucket.updates), (2, []), out)
        self.assertTrue(any(other[:8] in x and HEAD[:8] in x for x in out), out)


class NoGh(Env):
    def test_no_gh_call_and_no_guard_edit(self):
        with open(os.path.join(ROOT, "tools", "merge_queued_tick.py")) as fh:
            src = fh.read()
        tree = ast.parse(src)
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse(imported & {"subprocess", "urllib", "requests", "socket", "http", "dume"}, imported)
        k = kvl({"1": row4()})
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")), mock.patch.object(subprocess, "run", side_effect=AssertionError("a process was started")):
            rc, out = self.tick(k, [pr()], "--apply", "--allow", self.allow())
            self.assertEqual(rc, 0, out)
        out = []
        rc = mq().main(["--kv", "--prs", os.path.join(self.d, "missing.json")], opener=lambda by: kvl({}), out=out.append, clock=lambda: NOW)
        self.assertEqual(rc, 2)
        self.assertTrue(out and out[0].startswith("NOT CHECKED"), out)
        for tool in ("tools/merge_queued_tick.py", "tools/merge_failed_run.py"):      # AP8, static: no git state (a shallow CI clone has no origin/main ref): neither tool names the guard file, so it cannot edit it
            with open(os.path.join(ROOT, tool)) as f:
                self.assertNotIn("tower-ref/ledger_guard", f.read(), tool)


if __name__ == "__main__":
    unittest.main()
