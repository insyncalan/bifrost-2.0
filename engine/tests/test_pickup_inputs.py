"""clark-plan #2116: tools/pickup_inputs.py builds the 8 input files of tools/pickup_tick_run.py, and tools/pickup_cron.sh runs it and then ONE dry tick.
Nothing real is read: the KV, the Dum-E store, pr.list / pr.diff and git are fake readers handed in (--sources MODULE:FUNC or build(..., src, ...)).
LIMIT: the live readers are not run here; the fixture pickup_path in the cron test is a stub that checks the 8 files, not the real pickup_path."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402
from bifrost import points_hash as ph  # noqa: E402

NAMES = ("claims", "deps", "files", "bodies", "stamps", "adds", "on-main", "open-prs", "repos", "heads", "merged-prs")
FIVE = "## Five items\nSize: S\nSplit: none\nRisk: none\nTest cases:\n%s"
CASE = "1. it works (NEW) | test: engine/tests/test_new.py::test_a\n"


def body(tail=CASE, extra=""):
    return "Touches `engine/bifrost/a.py`.\n%s\n%s" % (extra, FIVE % tail)


def good_stamp(b):
    return "REVIEW APPROVE pm1 v%s" % ph.points_hash(b)[:8]


B10 = body(extra="Depends on #5 and #6\nRepo: clark")      # row 2169: clark only by a body Repo line
B11 = body("1. other (NEW) | test: engine/tests/test_old.py::test_there\n2. more (NEW) | test: engine/tests/test_old.py::test_not_there\n")
ROWS = {"10": {"stage": 1, "stage_numbering": 2}, "11": {"stage": 1, "stage_numbering": 2}, "5": {"stage": 5, "stage_numbering": 2}, "6": {"stage": 1, "stage_numbering": 2},
        "9": {"stage": 2, "stage_numbering": 2}}
DOCS = {"10": {"title": "Row 10 thing", "body": B10, "comments": [{"body": good_stamp(B10)}]},
        "11": {"title": "Bifrost Defect: x", "body": B11, "comments": [{"body": "REVIEW APPROVE pm1 v0badc0de"}]},
        "9": {"title": "busy", "body": "Touches `engine/bifrost/z.py`.", "comments": []}}
MAIN = {"engine/tests/test_new.py": ("absent", None), "engine/tests/test_old.py": ("present", "def test_there(self):\n    pass\n")}
PRS = {"code": {"complete": True, "prs": [{"number": 70, "title": "Row 9 thing", "files": [{"filename": "engine/bifrost/z.py"}]}]},
       pi.BIFROST_REPO: {"complete": True, "prs": [{"number": 71, "title": "x", "head": {"ref": "row-11"}}]}}
DIFFS = {("%s" % pi.BIFROST_REPO, 71): {"file_list": [{"filename": "tools/q.py"}]}}


MAIN_SHA = "d" * 40


class Src:
    """the handed-in readers; every call is recorded"""
    def __init__(self, docs=None, rows=None, main=None, prs=None):
        self.docs, self.rows_, self.main, self.prs, self.calls = DOCS if docs is None else docs, ROWS if rows is None else rows, MAIN if main is None else main, PRS if prs is None else prs, []

    def rows(self):
        return self.rows_

    def doc(self, t):
        self.calls.append(("doc", t))
        return self.docs.get(t)

    def main_sha(self, checkout):
        self.calls.append(("main_sha", checkout))
        return MAIN_SHA

    def main_file(self, checkout, path):
        self.calls.append(("main", checkout, path))
        return self.main.get(path, ("absent", None))

    def pr_list(self, repo):
        self.calls.append(("pr_list", repo))
        return self.prs.get(repo)

    def pr_diff(self, repo, n):
        self.calls.append(("pr_diff", repo, n))
        return DIFFS.get((repo, n))


def factory():
    return Src()


def run_main(src_spec, d, queue=("10", "11"), extra=()):
    q, c = os.path.join(d, "q.json"), os.path.join(d, "c.json")
    with open(q, "w") as fh:
        json.dump(list(queue), fh)
    with open(c, "w") as fh:
        json.dump({"10": "lead-a", "11": "lead-b"}, fh)
    return pi.main(["--queue", q, "--out", os.path.join(d, "out"), "--claims-map", c, "--checkout", d, "--clark-checkout", d, "--sources", src_spec, *extra])


class Tmp(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name

    def out(self, name):
        with open(os.path.join(self.d, "out", name + ".json")) as fh:
            return json.load(fh)


class Inputs(Tmp):
    def test_it_writes_the_eight_input_files_for_the_queue_rows(self):
        """name kept from PR 979 (a rename reads as a deleted test); since #2117 the files are TEN: the eight and repos.json + heads.json"""
        with mock.patch("builtins.print"):
            rc = run_main("%s:factory" % __name__, self.d)
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(f[:-5] for f in os.listdir(os.path.join(self.d, "out"))), sorted(NAMES))      # exactly the 8, no .tmp left
        for n in NAMES:
            self.assertIsNotNone(self.out(n))
        self.assertEqual(self.out("repos"), {"10": pi.CLARK_REPO, "11": pi.BIFROST_REPO})      # #2117: the repo of each queued ticket, Bifrost by its title, clark by its Repo line (row 2169)
        self.assertEqual(self.out("heads"), {pi.CLARK_REPO: MAIN_SHA, pi.BIFROST_REPO: MAIN_SHA})      # and the full main sha of each repo
        self.assertEqual(sorted(self.out("bodies")), ["10", "11", "9"])      # the queue rows and the stage 2-4 row
        self.assertEqual(self.out("open-prs"), {"9": {"pr": 70, "files": ["engine/bifrost/z.py"]}, "11": {"pr": 71, "files": ["tools/q.py"]}})

    def test_claims_deps_and_stamps_come_from_the_map_the_body_and_the_kv(self):
        files, notes = pi.build(["10", "11"], {"10": "lead-a"}, Src(), {"bifrost": self.d, "clark": self.d})
        self.assertEqual(notes, [])
        self.assertEqual(files["claims"], {"10": ["lead-a"], "11": []})      # 11 is not in the map and its KV row has no owner: read, none (row 2131)
        self.assertEqual(files["deps"]["10"], [{"ticket": "5", "merged": True}, {"ticket": "6", "merged": False}])
        self.assertEqual(files["deps"]["11"], [])
        self.assertEqual(files["stamps"], {"10": "current", "11": "stale"})
        d = dict(DOCS)
        d["11"] = dict(DOCS["11"], comments=[])
        self.assertEqual(pi.build(["11"], {}, Src(docs=d), {"bifrost": self.d})[0]["stamps"]["11"], "none")
        rows = dict(ROWS, **{"6": {"stage": 1}})      # a row with no stage_numbering: not checked, never false
        self.assertTrue(pi.build(["10"], {}, Src(rows=rows), {"clark": self.d})[0]["deps"]["10"][1]["merged"].startswith("not checked"))

    def test_a_new_case_adds_its_file_and_one_already_on_main_is_listed_on_main(self):
        files, notes = pi.build(["10", "11"], {}, Src(), {"bifrost": self.d, "clark": self.d})
        self.assertEqual(files["adds"]["10"], ["engine/tests/test_new.py"])      # new file: adds only
        self.assertEqual(files["adds"]["11"], ["engine/tests/test_old.py"])      # the case in an existing file that is already on main: adds AND on-main
        self.assertEqual(files["on-main"], ["engine/tests/test_old.py"])      # test_not_there is a new case in an existing file: adds no file, not on main
        self.assertEqual(notes, [])

    def test_a_repo_whose_main_sha_cannot_be_read_gets_no_repos_entry_and_is_not_checked(self):
        class NoSha(Src):
            def main_sha(self, checkout):
                return None
        files, notes = pi.build(["10", "11"], {}, NoSha(), {"bifrost": "/x", "clark": "/x"})
        self.assertEqual(files["repos"], {})
        self.assertEqual(files["heads"], {})
        self.assertTrue(all(n.startswith("NOT CHECKED: main sha of") for n in notes if "main sha" in n))
        self.assertEqual(len([n for n in notes if "main sha" in n]), 2)

    def test_git_main_sha_is_a_full_hex_sha_or_none(self):
        self.assertIsNone(pi.git_main_sha(os.path.join(self.d, "nope")))
        subprocess.run(["git", "init", "-q", self.d], check=True)
        self.assertIsNone(pi.git_main_sha(self.d))      # no origin/main in an empty repo

    def test_the_repo_name_passed_to_dume_for_a_bifrost_row_is_the_long_form_it_accepts(self):
        self.assertEqual(pi.BIFROST_REPO, "insyncalan/bifrost-2.0")      # the short name is refused by Dum-E ("not allowed", probed 06-12 18:46)
        self.assertEqual(pi.CLARK_REPO, "code")
        src = Src()
        pi.build(["11"], {}, src, {"bifrost": self.d, "clark": self.d})
        self.assertIn(("pr_list", "insyncalan/bifrost-2.0"), src.calls)
        self.assertIn(("pr_diff", "insyncalan/bifrost-2.0", 71), src.calls)

    def test_the_builder_makes_no_gh_call(self):
        with open(os.path.join(ROOT, "tools", "pickup_inputs.py")) as fh:
            src = fh.read()
        self.assertIsNone(re.search(r"""["']gh["']|\bgh\s+(api|pr|issue|run|repo)\b""", src))
        with mock.patch("subprocess.run", side_effect=AssertionError("a subprocess was started")):
            files, notes = pi.build(["10", "11"], {}, Src(), {"bifrost": self.d, "clark": self.d})
        self.assertEqual(notes, [])
        self.assertEqual(len(files), 11)      # #2125: and merged-prs.json

    def test_an_unreadable_fact_is_left_out_and_said_not_checked(self):
        docs = {k: v for k, v in DOCS.items() if k != "11"}
        os.makedirs(os.path.join(self.d, "out"))
        for n in NAMES:      # old files from an earlier run
            with open(os.path.join(self.d, "out", n + ".json"), "w") as fh:
                json.dump({"old": 1}, fh)
        spec = "%s:factory_short" % __name__
        with mock.patch("builtins.print") as pr:
            rc = run_main(spec, self.d)
        self.assertEqual(rc, 2)
        said = [c.args[0] for c in pr.call_args_list]
        self.assertEqual([s for s in said if s.startswith("NOT CHECKED")], ["NOT CHECKED: no stored copy of ticket 11"])
        self.assertNotIn("11", self.out("bodies"))
        self.assertIn("10", self.out("bodies"))
        self.assertNotIn("old", self.out("claims"))      # every file is rewritten whole
        # a partial PR list: open-prs.json is removed, not left old; the rest is written
        os.makedirs(os.path.join(self.d, "out"), exist_ok=True)
        with mock.patch("builtins.print") as pr2:
            rc = run_main("%s:factory_partial_prs" % __name__, self.d)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.d, "out", "open-prs.json")))
        self.assertTrue(any("open PRs of code were not read completely" in c.args[0] for c in pr2.call_args_list))
        self.assertEqual(docs.keys() & {"10"}, {"10"})


def factory_short():
    return Src(docs={k: v for k, v in DOCS.items() if k != "11"})


def factory_partial_prs():
    return Src(prs=dict(PRS, code={"complete": False, "prs": []}))


STUB_PICKUP_PATH = '''import json, os, sys
a = sys.argv[1:]
flags = {k[2:]: a[i + 1] for i, k in enumerate(a) if k.startswith("--") and i + 1 < len(a)}
need = ("queue", "claims", "deps", "files", "bodies", "stamps", "adds", "on-main", "open-prs", "repos", "heads")
missing = [n for n in need if n not in flags or not os.path.isfile(flags[n])]
assert not missing, missing
assert "--apply" not in a
bodies = json.load(open(flags["bodies"]))
rows = [{"ticket": t, "action": "pick" if t in bodies else "skip"} for t in json.load(open(flags["queue"]))]
print(json.dumps({"head": "a" * 40, "rows": rows}))
'''


class Cron(Tmp):
    def test_no_pickup_words_is_not_checked_and_nothing_runs(self):
        st = os.path.join(self.d, "state")
        os.makedirs(st)
        env = {k: v for k, v in os.environ.items() if k != "PICKUP_QUOTE"}
        r = subprocess.run(["bash", os.path.join(ROOT, "tools", "pickup_cron.sh")], capture_output=True, text=True, env=dict(env, PICKUP_STATE=st), timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NOT CHECKED: no pickup words", r.stdout)
        self.assertEqual(os.listdir(st), [])

    def test_the_cron_script_passes_the_eight_flags_and_a_fixture_dry_run_is_clean(self):
        with open(os.path.join(ROOT, "tools", "pickup_cron.sh")) as fh:
            script = fh.read()
        for n in NAMES:
            self.assertIn("--%s " % n + '"$I/%s.json"' % n, script)
        self.assertIn("--queue", script)
        self.assertIsNone(re.search(r"--apply", re.sub(r"(?m)^#.*$", "", script)))      # a comment may name it; the command never does
        st, ck = os.path.join(self.d, "state"), os.path.join(self.d, "ck")
        os.makedirs(os.path.join(ck, "tools"))
        os.makedirs(st)
        os.symlink(os.path.join(ROOT, "engine"), os.path.join(ck, "engine"))
        for f in ("pickup_inputs.py", "pickup_tick_run.py", "pickup_cron.sh"):
            shutil.copy(os.path.join(ROOT, "tools", f), os.path.join(ck, "tools", f))
        for name, obj in (("pickup-queue.json", ["10", "11"]), ("pickup-claims-map.json", {"10": "lead-a", "11": "lead-b"})):
            with open(os.path.join(st, name), "w") as fh:
                json.dump(obj, fh)
        with open(os.path.join(ck, "tools", "pickup_path.py"), "w") as fh:
            fh.write(STUB_PICKUP_PATH)
        env = dict(os.environ, PICKUP_STATE=st, PICKUP_CHECKOUT=ck, PICKUP_PYTHON=sys.executable, PICKUP_CLARK_CHECKOUT=ck, PICKUP_QUOTE="pickup test words 06-12 17:00",
                   PICKUP_INPUTS_EXTRA="--sources %s:factory" % __name__, PYTHONPATH=HERE)
        r = subprocess.run(["bash", os.path.join(ck, "tools", "pickup_cron.sh")], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"pickup-tick-run \S+ \S+ mode=dry tickets=2 picked=2 skipped=0 exit=0")
        with open(os.path.join(st, "pickup-tick-runs.jsonl")) as fh:
            last = [json.loads(ln) for ln in fh][-1]
        self.assertEqual((last["mode"], last["rc"], last["clean"], last["picked"], last["skipped"]), ("dry", 0, True, "2", "0"))


def queue_pr(n, ref, title="x", files=("tools/q.py",)):
    return {"number": n, "title": title, "head": {"ref": ref}, "files": [{"filename": f} for f in files]}


class MergifyQueue(unittest.TestCase):
    """row 2310: Mergify merge-queue temp PRs are skipped, counted in one note; every other row-less PR stays a clash"""

    def run_open(self, prs):
        src = Src(prs={pi.CLARK_REPO: {"complete": True, "prs": []}, pi.BIFROST_REPO: {"complete": True, "prs": prs}})
        notes = []
        return pi.open_prs(src, notes), notes

    def test_a_mergify_merge_queue_pr_is_skipped(self):
        out, notes = self.run_open([queue_pr(5, "mergify/merge-queue/abc123")])
        self.assertEqual([k for k in out if k.startswith("unknown:")], [])
        self.assertEqual(out, {})
        self.assertFalse(any(n.startswith("NOT CHECKED") for n in notes), notes)

    def test_skipped_queue_prs_are_counted_in_one_note(self):
        out, notes = self.run_open([queue_pr(n, "mergify/merge-queue/id%d" % n) for n in (5, 6, 7)])
        self.assertEqual(notes, ["skipped 3 Mergify merge-queue PR(s)"])
        self.assertEqual(out, {})

    def test_only_the_exact_queue_prefix_is_skipped(self):
        out, notes = self.run_open([queue_pr(1, "mergify/other"), queue_pr(2, "mergify/merge-queue"), queue_pr(3, "x-mergify/merge-queue/1")])
        self.assertEqual(sorted(out), sorted("unknown:%s#%d" % (pi.BIFROST_REPO, n) for n in (1, 2, 3)))
        self.assertFalse(any(n.startswith("skipped") for n in notes), notes)
        self.assertTrue(any(n.startswith("NOT CHECKED") for n in notes), notes)

    def test_a_queue_branch_with_a_row_title_keeps_its_row(self):
        out, notes = self.run_open([queue_pr(8, "mergify/merge-queue/zz", title="Row 42 thing")])
        self.assertEqual(sorted(out), ["42"])
        self.assertEqual(out["42"]["pr"], 8)
        self.assertEqual(notes, [])

    def test_the_existing_row_2163_rules_are_unchanged(self):
        out, notes = self.run_open([queue_pr(1, "row-7"), queue_pr(2, "other", title="Row 9 x"), queue_pr(3, "other", title="nothing")])
        self.assertEqual(sorted(out), ["7", "9", "unknown:%s#3" % pi.BIFROST_REPO])
        self.assertEqual(len([n for n in notes if n.startswith("NOT CHECKED")]), 2)
        self.assertFalse(any(n.startswith("skipped") for n in notes), notes)
        bad = Src(prs={pi.CLARK_REPO: {"complete": False, "prs": []}, pi.BIFROST_REPO: {"complete": True, "prs": []}})
        n2 = []
        self.assertIsNone(pi.open_prs(bad, n2))
        self.assertTrue(n2[0].startswith("NOT CHECKED"), n2)

    def test_only_a_skipped_note_exits_0_and_a_not_checked_note_exits_2(self):
        """row 2310: main() returns 0 when the only note starts 'skipped ' and 2 when a note is a NOT CHECKED line"""
        def only_queue():
            return Src(prs={pi.CLARK_REPO: {"complete": True, "prs": []}, pi.BIFROST_REPO: {"complete": True, "prs": [queue_pr(5, "mergify/merge-queue/abc")]}})

        def queue_and_unnamed():
            return Src(prs={pi.CLARK_REPO: {"complete": True, "prs": []}, pi.BIFROST_REPO: {"complete": True, "prs": [queue_pr(5, "mergify/merge-queue/abc"), queue_pr(6, "other", title="nothing")]}})
        for factory_name, want_rc, want_line in (("only_queue", 0, "skipped 1 Mergify merge-queue PR(s)"), ("queue_and_unnamed", 2, "NOT CHECKED")):
            with self.subTest(factory=factory_name), tempfile.TemporaryDirectory() as d:
                globals()["_f2310_" + factory_name] = locals()[factory_name]
                with mock.patch("builtins.print") as pr:
                    rc = run_main("%s:_f2310_%s" % (__name__, factory_name), d, queue=("10",))
                said = [c.args[0] for c in pr.call_args_list]
                self.assertEqual(rc, want_rc, said)
                self.assertTrue(any(s.startswith(want_line) for s in said), said)


if __name__ == "__main__":
    unittest.main()
