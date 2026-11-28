"""P9a-14: the hourly run hands every open PR of the list it already reads to the collector (live_reads.head_items, before mergeable_items), with the last head of each PR
kept in the hourly state file (state["heads"][repo] = {"<pr>": sha}), so a moved head of a clean open PR is one PR_HEAD_CHANGED (P9a-13 rule). Behind --head-feed, default off.
Offline: a stub http, recorded shapes, a temp ledger. LIMITS: no real answer of pulls?state=open (head.sha present for every PR is taken from the fixtures); head_items' NOT CHECKED
lines are returned and tested, but the hourly caller does not log them (as it does not log mergeable_items' lines); a head moved twice between two hours gives one fact (last saved head, newest head).
The old-reader check (test_14) reads the P9a-13 head d38f899e from git and is skipped where that commit is not in the repo.
Run: cd engine && python3 -m unittest tests.test_p9a_14_hourly_feed"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from bifrost import collector, drift_job, dume, github_lines, hourly, live_reads

T0 = 1_795_780_000 + 10 ** 7
HOUR = 3600
A, B, C = "a" * 40, "b" * 40, "c" * 40
OLD_HEAD = "d38f899e00c411cff06b4e0d0a9c8f316e3f54cf"


def pr(n=7, head=A, ref=None, title=None, state="open", merged=False, labels=(), mstate=None, draft=False):
    ref = ref if ref is not None else "row-%d" % (n + 2)
    p = {"number": n, "state": state, "merged": merged, "draft": draft, "head": {"sha": head, "ref": ref}, "title": title if title is not None else "Row %d" % (n + 2),
         "updated_at": "2026-11-27T09:30:00Z", "html_url": "https://example.test/%s" % n, "user": {"login": "cap"}, "labels": [{"name": x} for x in labels]}
    if mstate:
        p["mergeable_state"] = mstate
    return p


class Gh:
    """http(method, url, headers, data) -> (status, etag, body). prs[repo]: the open list; bodies[n]: the pulls/N body; fail: repos whose list answers 500; fail_page2: page 2 answers 500."""
    def __init__(self, prs=None, bodies=None, fail=(), fail_page2=()):
        self.prs, self.bodies, self.fail, self.fail_page2, self.calls = prs or {}, bodies or {}, set(fail), set(fail_page2), []

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url))
        if url.endswith("/graphql"):
            return 200, None, {"data": {"user": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}}}}
        if "/events" in url:
            return 200, "e", []
        if "/pulls?state=open" in url:
            repo = url.split("/repos/")[1].split("/pulls")[0]
            page = int(url.split("&page=")[1])
            if repo in self.fail or (page == 2 and repo in self.fail_page2):
                return 500, None, None
            return 200, "p", self.prs.get(repo, [])[(page - 1) * 100: page * 100]
        if "/pulls/" in url:
            n = int(url.rsplit("/", 1)[1])
            return (200, "b%s" % n, self.bodies[n]) if n in self.bodies else (404, None, None)
        return 200, "x", []


def transport(http, state, flag=True, repos=("o/r",)):
    return hourly.Transport(http, "tok", list(repos), "o", 3, state, head_feed=flag) if flag is not None else hourly.Transport(http, "tok", list(repos), "o", 3, state)


def hour(tr, h):
    return tr.github_facts(T0 + h * HOUR)


def heads(facts):
    return [(f["event"]["pr"], f["event"]["head_sha"], f["event"]["previous_head"], f["event"]["forced"]) for f in facts or [] if f.get("event", {}).get("kind") == "PR_HEAD_CHANGED"]


def kinds(facts):
    return [f["event"]["kind"] for f in facts or [] if isinstance(f.get("event"), dict)]


def run_hours(prs_per_hour, flag=True, state=None):
    """one transport per hour (a fresh Collector, as the real run), the same state dict (as the state file) -> (facts per hour, state, the call lists)."""
    state = {} if state is None else state
    out, calls = [], []
    for i, prs in enumerate(prs_per_hour):
        gh = Gh({"o/r": prs})
        out.append(hour(transport(gh, state, flag), i))
        calls.append(gh.calls)
    return out, state, calls


class Feed(unittest.TestCase):
    def test_1_clean_open_pr_whose_head_moved_gives_one_fact(self):
        out, state, _ = run_hours([[pr(7, A)], [pr(7, B)]])
        self.assertEqual(heads(out[0]), [])
        self.assertEqual(heads(out[1]), [(7, B, A, False)])
        self.assertEqual(state["heads"], {"o/r": {"7": B}})

    def test_2_same_head_every_hour_gives_none(self):
        state = {}
        for i in range(5):
            self.assertEqual(heads(hour(transport(Gh({"o/r": [pr(7, A)]}), state), i)), [])
            self.assertEqual(state["heads"]["o/r"], {"7": A})

    def test_3_first_hour_with_the_flag_saves_heads_gives_no_fact(self):
        prs = [pr(7, A), pr(8, B), pr(9, C)]
        out, state, _ = run_hours([prs])
        self.assertEqual(heads(out[0]), [])
        self.assertEqual(state["heads"], {"o/r": {"7": A, "8": B, "9": C}})

    def test_4_flag_off_changes_nothing(self):
        out, state, calls = run_hours([[pr(7, A)], [pr(7, B)]], flag=False)
        self.assertEqual([heads(o) for o in out], [[], []])
        self.assertNotIn("heads", state)
        again, state2, calls2 = run_hours([[pr(7, A)], [pr(7, B)]], flag=None)      # the transport built as on main: no head_feed argument
        self.assertEqual((out, calls, state), (again, calls2, state2))
        self.assertFalse(hourly.Transport(Gh(), "t", ["o/r"], "o", 3, {}).head_feed)

    def test_5_mergeable_items_pins_unchanged(self):
        root = ENGINE.parent
        r = subprocess.run(["git", "-C", str(root), "diff", "--name-only", OLD_HEAD, "--", "engine/tests/test_p7_d2_clean_queued.py", "engine/tests/test_p9b_live_reads.py"], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("git or the P9a-13 head is not here")
        self.assertEqual(r.stdout.strip(), "")
        import unittest as u
        res = u.TextTestRunner(stream=open(os.devnull, "w")).run(u.defaultTestLoader.loadTestsFromNames(["tests.test_p7_d2_clean_queued", "tests.test_p9b_live_reads"]))
        self.assertEqual((res.testsRun > 0, res.wasSuccessful()), (True, True))
        a = live_reads.mergeable_items.__code__.co_varnames[:6]
        self.assertEqual(a, ("poller", "repo", "prs", "hour", "state", "dume_get"))

    def test_6_failed_list_read_is_not_a_fact_and_keeps_heads(self):
        for kw in ({"fail": ["o/r"]}, {"fail_page2": ["o/r"]}):
            state = {}
            hour(transport(Gh({"o/r": [pr(7, A)]}), state), 0)
            before = json.dumps(state, sort_keys=True)
            many = [pr(7, B)] + [pr(100 + i, A) for i in range(100)]
            gh = Gh({"o/r": many}, **kw)
            self.assertIsNone(hour(transport(gh, state), 1))
            self.assertEqual(json.dumps(state, sort_keys=True), before)
        with tempfile.TemporaryDirectory() as d:      # the drift log names the unread GitHub read
            gw = dume.Gateway(os.path.join(d, "l.db"), now=lambda: T0, backup=False)
            self.addCleanup(gw.close)
            tr = transport(Gh({"o/r": [pr(7, B)]}, fail=["o/r"]), state)
            drift_job.run_hour(tr, gw, os.path.join(d, "drift.log"), T0 + HOUR, lambda x: None)
            log = open(os.path.join(d, "drift.log")).read()
            self.assertIn("NOT CHECKED", log)
            self.assertIn("not-checked:github", log)
            self.assertEqual(json.dumps(state, sort_keys=True), before)

    def test_7_bad_head_is_not_checked_and_keeps_saved_head(self):
        c = collector.Collector(lambda l: None)
        got = live_reads.head_items(c, "o/r", [pr(7, "xyz")], {"7": A})
        self.assertEqual(got["items"], [])
        self.assertEqual(len(got["lines"]), 1)
        self.assertIn("NOT CHECKED", got["lines"][0]["line"])
        self.assertIn("7", got["lines"][0]["line"])
        self.assertEqual(got["heads"], {"7": A})
        state = {}
        hour(transport(Gh({"o/r": [pr(7, A)]}), state), 0)
        self.assertEqual(heads(hour(transport(Gh({"o/r": [pr(7, "xyz")]}), state), 1)), [])
        self.assertEqual(state["heads"]["o/r"], {"7": A})
        self.assertEqual(heads(hour(transport(Gh({"o/r": [pr(7, B)]}), state), 2)), [(7, B, A, False)])

    def test_8_closed_merged_draft_and_no_row_give_none(self):
        queue = pr(8, B, ref="mergify/merge-queue/abc", title="merge queue: checking #7 on main (3a41155)")
        odd = [pr(7, A), pr(9, A, merged=True), pr(10, A, state="closed"), queue, pr(11, A, ref="feature-x", title="x")]
        state = {}
        hour(transport(Gh({"o/r": odd}), state), 0)
        moved = [pr(7, B), pr(9, B, merged=True), pr(10, B, state="closed"), pr(8, C, ref="mergify/merge-queue/abc", title="merge queue: checking #7 on main (3a41155)"), pr(11, B, ref="feature-x", title="x")]
        out = hour(transport(Gh({"o/r": moved}), state), 1)
        self.assertEqual([h[0] for h in heads(out)], [7])      # only the open PR with a row
        self.assertEqual(sorted(state["heads"]["o/r"]), ["11", "7"])      # no merged, closed or queue draft in the saved heads
        d1 = {}
        hour(transport(Gh({"o/r": [pr(12, A, draft=True)]}), d1), 0)
        self.assertEqual(heads(hour(transport(Gh({"o/r": [pr(12, B, draft=True)]}), d1), 1)), [(12, B, A, False)])      # a GitHub draft gives a fact (the P9a-13 rule)

    def test_9_dirty_queued_pr_with_moved_head_gives_one_fact_not_two(self):
        state = {}
        hour(transport(Gh({"o/r": [pr(7, A, labels=["queue"])], "x": []}, bodies={7: pr(7, A, labels=["queue"], mstate="clean")}), state), 0)
        gh = Gh({"o/r": [pr(7, B, labels=["queue"])]}, bodies={7: pr(7, B, labels=["queue"], mstate="dirty")})
        out = hour(transport(gh, state), 1)
        self.assertEqual(kinds(out), ["PR_HEAD_CHANGED", "MERGE_FAILED"])      # the head feed runs first: one of each, in that order
        self.assertEqual(heads(out), [(7, B, A, False)])

    def test_10_live_synchronize_then_hourly_read_is_one_ledger_event(self):
        live = []
        collector.Collector(live.append).ingest({"event": "pull_request", "payload": {"action": "synchronize", "number": 7, "before": A, "after": B, "sender": {"login": "cap"}, "pull_request": pr(7, B)}})      # the pusher is the PR's author, and updated_at is the read's: the same content
        state = {}
        hour(transport(Gh({"o/r": [pr(7, A)]}), state), 0)
        hourly_env = hour(transport(Gh({"o/r": [pr(7, B)]}), state), 1)
        self.assertEqual(len(heads(hourly_env)), 1)
        with tempfile.TemporaryDirectory() as d:
            gw = dume.Gateway(os.path.join(d, "l.db"), now=lambda: T0, backup=False)
            self.addCleanup(gw.close)
            first = github_lines.handed_on(live)
            self.assertEqual([gw.take_in(e) for e in first], ["queued"])
            r = gw.replay()
            self.assertEqual((r["applied"], r["rejected"]), (1, 0))
            second = [e for e in hourly_env if e["event"]["kind"] == "PR_HEAD_CHANGED"]
            self.assertEqual([gw.take_in(e) for e in second], ["duplicate"])
            r2 = gw.replay()
            self.assertEqual((r2["applied"], r2["rejected"]), (0, 0))
            self.assertEqual(gw.con.execute("SELECT count(*) FROM event_log WHERE kind='PR_HEAD_CHANGED'").fetchone()[0], 1)
            # LIMIT, pinned: a synchronize whose sender is not the PR author (or whose time is not the read's updated_at) is other content under the same id: the gateway lists the
            # hourly line as rejected (IR-3), on record; the ledger still holds the one event
            other = dict(first[0], actor="someone-else")
            gw2 = dume.Gateway(os.path.join(d, "l2.db"), now=lambda: T0, backup=False)
            self.addCleanup(gw2.close)
            self.assertEqual((gw2.take_in(other), gw2.take_in(second[0])), ("queued", "rejected"))
            self.assertEqual(gw2.replay()["applied"], 1)

    def test_11_pr_that_left_the_list_drops_out_of_saved_heads(self):
        state = {}
        hour(transport(Gh({"o/r": [pr(7, A), pr(8, A)]}), state), 0)
        hour(transport(Gh({"o/r": [pr(8, A)]}), state), 1)
        self.assertEqual(state["heads"]["o/r"], {"8": A})
        hour(transport(Gh({"o/r": [pr(7, B), pr(8, A)]}), state), 2)      # reopened with a new head: no saved head
        self.assertEqual(heads(hour(transport(Gh({"o/r": [pr(7, C), pr(8, A)]}), state), 3)), [(7, C, B, False)])
        state2 = {}
        hour(transport(Gh({"o/r": [pr(7, A)]}), state2), 0)
        hour(transport(Gh({"o/r": []}), state2), 1)
        out = hour(transport(Gh({"o/r": [pr(7, B)]}), state2), 2)
        self.assertEqual(heads(out), [])

    def test_12_call_budget_is_unchanged(self):
        prs = [pr(7, A), pr(8, B), pr(9, C)]
        _, _, on = run_hours([prs, prs], flag=True)
        _, _, off = run_hours([prs, prs], flag=False)
        self.assertEqual(on, off)

    def test_13_argparse_flag(self):
        seen = []
        real = hourly.Transport

        class Spy(real):
            def __init__(self, *a, **k):
                seen.append(k.get("head_feed", "absent"))
                super().__init__(*a, **k)
        hourly.Transport = Spy
        self.addCleanup(setattr, hourly, "Transport", real)
        for extra in ([], ["--head-feed"]):
            with tempfile.TemporaryDirectory() as d:
                argv = ["--ledger", d + "/l.db", "--drift-log", d + "/d.log", "--shadow", d + "/s.jsonl", "--state", d + "/st.json", "--repos", "o/r"] + extra
                rc = hourly.main(argv, http=Gh({"o/r": [pr(7, A)]}), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0)
                self.assertEqual(rc, 0)
                st = json.load(open(d + "/st.json"))
                self.assertEqual("heads" in st, bool(extra))
        self.assertEqual([bool(x) for x in seen], [False, True])
        self.assertIs(seen[0] is False or seen[0] == "absent", True)


OLD_RUN = r'''
import sys, json
sys.path.insert(0, sys.argv[1])
from bifrost import hourly
class Http:
    def __call__(self, m, u, h, d=None):
        if u.endswith("/graphql"):
            return 200, None, {"data": {"user": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}}}}
        if "/pulls?" in u:
            return 200, "p", []
        return 200, "e", []
d = sys.argv[2]
rc = hourly.main(["--ledger", d + "/old.db", "--drift-log", d + "/old.log", "--shadow", d + "/old.jsonl", "--state", sys.argv[3], "--repos", "o/r"], http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: %d)
print(rc)
''' % T0


class StateFile(unittest.TestCase):
    def new_main(self, d, state_path, flag=True, prs=None):
        argv = ["--ledger", d + "/l.db", "--drift-log", d + "/d.log", "--shadow", d + "/s.jsonl", "--state", state_path, "--repos", "o/r"] + (["--head-feed"] if flag else [])
        return hourly.main(argv, http=Gh({"o/r": prs or [pr(7, A)]}), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0)

    def test_14_state_file_compat(self):
        with tempfile.TemporaryDirectory() as d:
            old = d + "/old-state.json"      # (a) a state file as the P9a-13 code wrote it: no heads map
            json.dump({"etags": {}, "merges": {}, "unknown": {}}, open(old, "w"))
            self.assertEqual(self.new_main(d, old), 0)
            self.assertEqual(json.load(open(old))["heads"], {"o/r": {"7": A}})
            for bad in ("{}", '{"heads": null}', '{"heads": []}', '{"heads": {"o/r": 5}}', '{"heads": {"o/r": {"x": "y", "7": "zz"}}}'):      # missing, or damaged: never a crash, never a fact
                st = {}
                p = d + "/s.json"
                open(p, "w").write(bad)
                st = json.load(open(p))
                self.assertEqual(heads(hour(transport(Gh({"o/r": [pr(7, B)]}), st), 0)), [])
                self.assertEqual(st["heads"], {"o/r": {"7": B}})
            # (b) the state the new code wrote is read by the P9a-13 reader (an unknown extra key does not break it), and its own keys stay
            r = subprocess.run(["git", "-C", str(ENGINE.parent), "archive", OLD_HEAD, "engine/bifrost", "engine/migrations", "rules"], capture_output=True)
            if r.returncode != 0:
                self.skipTest("the P9a-13 head is not in this repo")
            oldtree = d + "/oldtree"
            os.mkdir(oldtree)
            subprocess.run(["tar", "-x", "-C", oldtree], input=r.stdout, check=True)
            new_state = d + "/new-state.json"
            self.assertEqual(self.new_main(d, new_state), 0)
            self.assertIn("heads", json.load(open(new_state)))
            out = subprocess.run([sys.executable, "-I", "-c", OLD_RUN, oldtree + "/engine", d, new_state], capture_output=True, text=True)
            self.assertEqual((out.returncode, out.stdout.strip().splitlines()[-1:]), (0, ["0"]), out.stderr)
            self.assertIn("etags", json.load(open(new_state)))


if __name__ == "__main__":
    unittest.main()
