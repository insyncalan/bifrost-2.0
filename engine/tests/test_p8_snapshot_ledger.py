"""P8 snapshot from the ledger (27-11 ruling: ONE source = the ledger): cut_snapshot.snapshot_from_ledger(ledger, last_release, ...) builds the snapshot
cut_plan.make_plan reads from bifrost.merged.rows only. The ledger of each test is written the real way (collector lines -> merged.envelope -> dume.queue_out ->
Gateway.replay, as tests/test_p9a_merged_facts.py does). Fixture = the two real queue merges of 27-11: PR 2504 (merge 3a411558, draft PR 2505 head 87bc5cff on
mergify/merge-queue/2980589793, tree 03dd0c2b on both, run 45961955722, merged by the Mergify bot) and a merge by a person for contrast.
LIMIT: no network, no real Dum-E request, no real Mergify run: fixtures and a scratch git repo only."""
import contextlib
import datetime
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT / "tower"))
import cut_plan  # noqa: E402
import cut_snapshot as S  # noqa: E402
from bifrost import collector, dume, merged  # noqa: E402

BOT = "mergify[bot]"
REPO = "insyncalan/clark"
M = "3a41155846fe1ac2ebdf4aacbedb915fa81c09b9"       # PR 2504 merge commit
T = "87bc5cff7a35c32890d38f94167ddc715a206d62"       # draft PR 2505 head
HEAD = "b7837ff3e8e804e293e6ec9571adeb1ea7d7be87"
TREE = "03dd0c2b" + "d542216194be5d16ec170e3122d90184"[:32]
HAND = "bc965184ddad2044a4f0659649812f8a06827e80"
QUEUE = {"pr": 2505, "head_sha": T, "head_ref": "mergify/merge-queue/2980589793", "tree": TREE, "conclusion": "success",
         "run_url": "https://github.com/insyncalan/clark/actions/runs/45961955722/job/140388639344", "run_id": 45961955722}
FILES = ["src/clark/app.py", "tests/test_app.py"]
LAST = {"tag": "v1.0.0", "sha": "0" * 40, "date": "2026-11-26T20:00:00Z"}
NOW = "2026-11-27T12:00:00+04:00"
CLOCK = int(datetime.datetime(2026, 11, 27, 10, tzinfo=datetime.timezone.utc).timestamp())


def item(n, row, sha, at, by, facts="given", repo=REPO):
    pr = {"number": n, "title": "Row %s: a change" % row, "state": "closed", "merged": True, "merged_at": at, "merge_commit_sha": sha,
          "head": {"sha": HEAD, "ref": "row-%s" % row}, "merged_by": {"login": by} if by else None, "html_url": "https://github.com/%s/pull/%d" % (repo, n)}
    if facts == "given":
        pr["merge_facts"] = {"tree": TREE, "files": list(FILES), "queue": dict(QUEUE)}
    elif isinstance(facts, dict):
        pr["merge_facts"] = facts
    return {"event": "pull_request", "delivery": "d-%d" % n, "payload": {"action": "closed", "number": n, "pull_request": pr,
                                                                         "sender": {"login": by or "someone"}, "repository": {"full_name": repo}}}


def real(n=2504, row="1712", sha=M, at="2026-11-27T08:14:45Z", by=BOT, facts="given"):
    return item(n, row, sha, at, by, facts)


class Ledger(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p8sl-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")

    def build(self, *items):
        """a fresh ledger: tickets at stage 4, then every merge line through the real queue and the gateway."""
        self.count = getattr(self, "count", 0) + 1
        self.path = os.path.join(self.dir.name, "ledger%d.db" % self.count)
        gw = dume.Gateway(self.path, now=lambda: CLOCK)
        try:
            for i, it in enumerate(items):
                row = it["payload"]["pull_request"]["title"].split()[1].rstrip(":")
                got = gw.append({"ticket": row, "seq": 1, "source": "engine", "source_id": "%s-c" % row, "event": {"kind": "TICKET_CREATED"}, "stage": 4,
                                 "actor": "dume-bot", "role": "Engine", "ts": CLOCK - 7200 - i})
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()
        out = []
        c = collector.Collector(out.append, merge_facts=True)
        for it in items:
            c.ingest(it)
        for line in out:
            if line["name"] in ("MERGED", "MERGE_FACTS"):
                env = merged.envelope(line)
                self.assertIsNotNone(env, line)
                dume.queue_out(self.path, env, CLOCK)
        gw = dume.Gateway(self.path, now=lambda: CLOCK)
        try:
            self.assertEqual(gw.replay()["rejected"], 0)
        finally:
            gw.close()
        return self.path

    def snap(self, *items, **kw):
        return S.snapshot_from_ledger(self.build(*items), kw.pop("last", LAST), REPO, now=NOW, **kw)

    def snap_ready(self, *items):
        """The snapshot with two leads READY on every sha and no epic: the gate is tested in tests.test_p8_two_lead_ready, here the pick of the sha is."""
        s = self.snap(*items)
        s["ready"] = [{"lead": l, "sha": c["sha"], "evidence": "ran the suite on the sha", "ready": True} for c in s["main"] for l in ("lead-a", "lead-b")]
        return s

    def green(self, *items):
        return self.snap(*items)["main"]


class FromLedger(Ledger):
    def test_1_the_real_queue_merge_is_green_from_ledger_facts_alone(self):
        s = self.snap(real())
        self.assertEqual(s["main"], [{"sha": M, "mergify": "success", "why": "", "tested_sha": T, "draft_pr": 2505, "run": QUEUE["run_url"]}])
        self.assertEqual(s["merges"], [{"row": "1712", "pr": 2504, "merge_sha": M, "files": FILES, "stage": "5", "work": "active", "release": None,
                                        "merged_at": "2026-11-27T12:14:45+04:00", "merged_by": BOT, "ledger_known": True}])
        self.assertEqual((s["last_release"], s["next_tag"], s["built_at"], s["sources"]), (LAST, "v1.0.1", NOW, ["ledger: bifrost.merged.rows", "ledger: CUT_READY and EPIC_SPLIT events"]))
        self.assertEqual(set(s), {"last_release", "next_tag", "merges", "main", "mac", "built_at", "sources", "limits", "ready", "resolutions", "epics"})

    def test_2_a_merge_by_a_person_is_not_green(self):
        g = self.green(real(2502, "1710", HAND, "2026-11-27T05:40:21Z", "owner-account"))[0]
        self.assertEqual((g["sha"], g["mergify"]), (HAND, None))
        self.assertIn("merged by a person (owner-account)", g["why"])

    def test_3_trees_that_differ_are_not_green(self):
        q = dict(QUEUE, tree="1" * 40)
        g = self.green(real(facts={"tree": TREE, "files": FILES, "queue": q}))[0]
        self.assertEqual(g["mergify"], None)
        self.assertIn("trees differ", g["why"])
        g = self.green(real(facts={"tree": TREE, "files": FILES, "queue": dict(QUEUE, conclusion="failure")}))[0]
        self.assertEqual(g["mergify"], None)
        g = self.green(real(facts={"tree": TREE, "files": FILES, "queue": dict(QUEUE, head_ref="feature/x")}))[0]
        self.assertEqual(g["mergify"], None)

    def test_4_a_missing_fact_is_not_checked_and_names_the_fact(self):
        cases = (("queue", {"tree": TREE, "files": FILES}), ("queue.tree", {"tree": TREE, "files": FILES, "queue": dict(QUEUE, tree=None)}),
                 ("queue.conclusion", {"tree": TREE, "files": FILES, "queue": dict(QUEUE, conclusion=None)}),
                 ("queue.head_ref", {"tree": TREE, "files": FILES, "queue": dict(QUEUE, head_ref=None)}),
                 ("tree", {"files": FILES, "queue": QUEUE}))
        for fact, facts in cases:
            with self.subTest(fact):
                g = self.green(real(facts=facts))[0]
                self.assertIsNone(g["mergify"])
                self.assertTrue(g["why"].startswith("not checked: ") and fact in g["why"], g["why"])
        g = self.green(real(by=None))[0]
        self.assertTrue(g["mergify"] is None and g["why"].startswith("not checked: ") and "merged_by" in g["why"], g["why"])

    def test_5_files_not_read_raises_and_names_the_pr_but_an_empty_list_is_fine(self):
        path = self.build(real(), real(2506, "1720", "e" * 40, "2026-11-27T09:00:00Z", BOT, facts={"tree": TREE, "queue": QUEUE}))
        with self.assertRaises(S.SnapshotError) as e:
            S.snapshot_from_ledger(path, LAST, REPO, now=NOW)
        self.assertIn("2506", str(e.exception))
        self.assertNotIn("2504", str(e.exception))
        self.assertIn("not checked is not a pass", str(e.exception))
        self.assertEqual(self.snap(real(facts={"tree": TREE, "files": [], "queue": QUEUE}))["merges"][0]["files"], [])

    def test_6_the_window_is_by_date_a_merge_before_the_release_is_left_out(self):
        s = self.snap(real(), real(2490, "1700", "c" * 40, "2026-11-26T18:00:00Z", BOT), real(2491, "1701", "d" * 40, "2026-11-26T20:00:00Z", BOT))
        self.assertEqual([m["pr"] for m in s["merges"]], [2504])         # not before, and not at the release time itself
        self.assertEqual([c["sha"] for c in s["main"]], [M])
        newer = self.snap(real(), real(2506, "1720", "e" * 40, "2026-11-27T09:00:00Z", BOT))
        self.assertEqual([m["pr"] for m in newer["merges"]], [2506, 2504])      # newest first
        self.assertEqual([c["sha"] for c in newer["main"]], ["e" * 40, M])

    def test_7_a_ticket_with_no_state_keeps_the_merge_with_stage_unknown_and_says_so(self):
        path = self.build(real())
        con = sqlite3.connect(path)                                   # the ticket's state is gone (the one hand-made change of this file)
        con.execute("DELETE FROM ticket_state")
        con.commit()
        con.close()
        s = S.snapshot_from_ledger(path, LAST, REPO, now=NOW)
        self.assertEqual([(m["pr"], m["stage"]) for m in s["merges"]], [(2504, "unknown")])
        self.assertFalse(cut_plan.releasable(s["merges"][0]))
        self.assertTrue(any("2504" in x and "stage" in x for x in s["limits"]), s["limits"])

    def test_the_snapshot_carries_the_leads_cut_ready_events_of_the_ledger_and_the_epics_it_is_given_none_is_not_checked(self):
        s = self.snap(real(11, "1711", "a" * 40, "2026-11-27T08:00:00Z", BOT))
        self.assertEqual((s["ready"], s["resolutions"], s["epics"]), ([], [], []))       # no statements: no cut; no epic events: no epic

    def _epics_path(self, n):
        path = self.build(real(11, "1711", "a" * 40, "2026-11-27T08:00:00Z", BOT))
        self._events(path, [("EPIC_SPLIT", {"epic": str(i), "title": "Epic - 2 Features big", "parts": ["1711", "1999"]}) for i in range(1, n + 1)])
        return path

    def test_live_epics_the_shadow_lacks_are_not_checked_never_ok(self):
        for live, shadow in ((3, 0), (3, 2)):
            with self.assertRaises(S.SnapshotError) as e:
                S.snapshot_from_ledger(self._epics_path(shadow), LAST, REPO, now=NOW, live_epics=live)
            self.assertEqual(str(e.exception), "epics NOT CHECKED: live ledger has %d epics, the shadow has %d" % (live, shadow))
        for live, shadow in ((2, 2), (0, 0)):
            s = S.snapshot_from_ledger(self._epics_path(shadow), LAST, REPO, now=NOW, live_epics=live)
            self.assertEqual(len(s["epics"]), shadow)
            self.assertFalse(any("NOT compared" in x for x in s["limits"]), s["limits"])

    def test_live_epics_not_given_the_snapshot_is_as_before_and_limits_says_not_compared(self):
        s = S.snapshot_from_ledger(self._epics_path(2), LAST, REPO, now=NOW)
        self.assertEqual(len(s["epics"]), 2)
        self.assertEqual([x for x in s["limits"] if "epics" in x], ["epics: the live ledger's epics were NOT compared with the shadow's (live_epics not given)"])

    def test_the_cli_flag_live_epics_reaches_the_snapshot(self):
        path = self._epics_path(1)
        out = os.path.join(self.dir.name, "o.json")
        argv = ["--ledger", path, "--repo", REPO, "--last-tag", LAST["tag"], "--last-sha", LAST["sha"], "--last-date", LAST["date"], "--out", out]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.main(argv + ["--live-epics", "4"]), 2)
        self.assertIn("epics NOT CHECKED: live ledger has 4 epics, the shadow has 1", err.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.main(argv + ["--live-epics", "1"]), 0)

    def _events(self, path, events):
        gw = dume.Gateway(path, now=lambda: CLOCK)
        try:
            for i, (kind, body) in enumerate(events):                      # an EPIC_SPLIT is written on its epic's ticket, which is the epic's key
                got = gw.append({"ticket": body["epic"] if kind == "EPIC_SPLIT" else "cut-x", "seq": i + 1 if kind != "EPIC_SPLIT" else 1, "source": "cut-ready", "source_id": "e%d" % i, "actor": "lead-a", "role": "Engine", "ts": CLOCK + i,
                                 "outside_pipeline": True, "event": dict(body, kind=kind)})
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def test_the_snapshot_takes_the_resolutions_and_the_epics_from_the_ledger_and_a_part_is_merged_when_its_row_is_a_merged_row(self):
        path = self.build(real(11, "1711", "a" * 40, "2026-11-27T08:00:00Z", BOT))
        self._events(path, [("CUT_READY", {"lead": "lead-a", "sha": "a" * 40, "evidence": "ran", "ready": True}),
                            ("CUT_READY_RESOLVED", {"sha": "a" * 40, "command": "make test", "exit": 0}),
                            ("EPIC_SPLIT", {"epic": "E1", "title": "Epic - 2 Features big", "parts": ["1711", "1999"]})])
        s = S.snapshot_from_ledger(path, LAST, REPO, now=NOW)
        self.assertEqual([r["lead"] for r in s["ready"]], ["lead-a"])
        self.assertEqual([(r["sha"], r["command"], r["exit"]) for r in s["resolutions"]], [("a" * 40, "make test", 0)])
        self.assertEqual([(e["epic"], [(p["row"], p["merged"]) for p in e["parts"]]) for e in s["epics"]], [("E1", [("1711", True), ("1999", False)])])

    def test_events_the_snapshot_cannot_read_are_a_snapshot_error_not_a_crash(self):
        path = self.build(real(11, "1711", "a" * 40, "2026-11-27T08:00:00Z", BOT))
        for exc in (sqlite3.OperationalError("no such table"), ValueError("bad json"), KeyError("x")):           # the table is gone / a body is not json
            with mock.patch.object(S.cut_ready, "ready_from_ledger", side_effect=exc):
                with self.assertRaises(S.SnapshotError) as e:
                    S.snapshot_from_ledger(path, LAST, REPO, now=NOW)
                self.assertIn("CUT_READY", str(e.exception))
        with mock.patch.object(S.cut_ready, "epics_from_ledger", side_effect=ValueError("bad")):
            with self.assertRaises(S.SnapshotError):
                S.snapshot_from_ledger(path, LAST, REPO, now=NOW)

    def test_8_the_snapshot_feeds_make_plan_and_the_green_sha_is_picked(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            shas = []
            for name in ("one", "two", "three"):
                Path(d, name).write_text(name)
                git("add", name)
                git("commit", "-q", "-m", name)
                shas.append(git("rev-parse", "HEAD"))
            c1, c2, c3 = shas
            snap = self.snap_ready(real(11, "1711", c1, "2026-11-27T08:00:00Z", BOT), real(12, "1712", c2, "2026-11-27T08:10:00Z", BOT),
                             real(13, "1713", c3, "2026-11-27T08:20:00Z", "owner-account"))
            self.assertEqual([c["mergify"] for c in snap["main"]], [None, "success", "success"])
            plan = cut_plan.make_plan(snap, NOW, True, cut_plan.git_is_ancestor(d), main_ref="HEAD")
            self.assertTrue(plan["cut"], plan["reason"])
            self.assertEqual(plan["sha"], c2)                                 # c3 is newer but a person merged it
            self.assertEqual((plan["user_visible"], plan["released"], plan["stays_5"]), (2, ["1712", "1711"], ["1713"]))


class Command(Ledger):
    def run_main(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            try:
                code = S.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, err.getvalue()

    def test_9_the_command_exit_codes_with_last_flags_and_no_request_at_all(self):
        class NoClient:
            def __getattr__(self, name):
                raise AssertionError("the Dum-E client was touched: " + name)
        out = os.path.join(self.dir.name, "snap.json")
        flags = ["--last-tag", "v1.0.0", "--last-sha", "0" * 40, "--last-date", "2026-11-26T20:00:00Z"]
        path = self.build(real())
        with mock.patch.dict(sys.modules, {"dume_steps": NoClient()}):
            self.assertEqual(self.run_main("--out", out, "--ledger", path, "--repo", REPO, *flags)[0], 0)
            snap = json.load(open(out))
            self.assertEqual((snap["last_release"]["tag"], snap["main"][0]["mergify"], snap["sources"]), ("v1.0.0", "success", ["ledger: bifrost.merged.rows", "ledger: CUT_READY and EPIC_SPLIT events"]))
            os.remove(out)
            rows = os.path.join(self.dir.name, "rows.json")
            Path(rows).write_text("{}")
            bad = (("--rows", rows, *flags), ("--last-tag", "v1.0.0"), ("--last-sha", "x" * 5, "--last-tag", "v1", "--last-date", "2026-11-26T20:00:00Z"))
            for extra in bad:
                self.assertEqual(self.run_main("--out", out, "--ledger", path, *extra)[0], 2, extra)
            self.assertEqual(self.run_main("--out", out, "--ledger", os.path.join(self.dir.name, "none.db"), *flags)[0], 2)
            self.assertFalse(os.path.exists(out))                              # nothing written on exit 2
        path = self.build(real(facts={"tree": TREE, "queue": QUEUE}))
        with mock.patch.dict(sys.modules, {"dume_steps": NoClient()}):
            code, err = self.run_main("--out", out, "--ledger", path, "--repo", REPO, *flags)
        self.assertEqual(code, 2)
        self.assertIn("2504", err)
        self.assertFalse(os.path.exists(out))

    def test_10_the_real_command_runs_from_engine_as_its_own_process(self):
        """Found in the read of abb7e57: `python3 release/cut_snapshot.py --ledger ...` could not import bifrost (engine/ was not on the path); the in-process test hid it."""
        out = os.path.join(self.dir.name, "snap.json")
        r = subprocess.run([sys.executable, "release/cut_snapshot.py", "--out", out, "--ledger", self.build(real()), "--repo", REPO, "--last-tag", "v1.0.0",
                            "--last-sha", "0" * 40, "--last-date", "2026-11-26T20:00:00Z"], cwd=str(ROOT), capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.load(open(out))["main"][0]["mergify"], "success")


if __name__ == "__main__":
    unittest.main()
