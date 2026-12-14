"""Row 2333: tools/pickup_path.py main_kv builds a read-only head reader and hands it to run_kv (head_reader=...).
Without --repos: build_results.live_head_reader() (the one default repo); with --repos FILE: live_head_reader(repos=load_repos(FILE)).
The tests drive the REAL main_kv, run_kv, kv_decide, gather and entry_check; only the outside is faked (the KV, the controls, the Dum-E commit.get source, the argument namespace).
The fakes follow engine/tests/test_defect_2146.py (a fake reader, a fake KV). LIMIT: fakes only, no live Dum-E call is made."""
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import head_source  # noqa: E402
import pickup_path  # noqa: E402
from test_defect_2146 import BH, DATA, HEAD, PASS_GR, QUOTE, Rd  # noqa: E402

REPO_A, REPO_B = "insyncalan/bifrost-2.0", "code"      # the two names repos.json may hold (pickup_inputs.ALLOWED_REPOS); "code" is clark, read as insyncalan/clark


class FakeKV:
    """the fake KV of test_defect_2146: rows() only, nothing else is allowed to be called"""
    failed = ()

    def __init__(self, rows):
        self._rows, self.closed = rows, False

    def rows(self):
        return self._rows

    def close(self):
        self.closed = True


class Source:
    """the Dum-E commit.get source: reader(repo, branch) -> a Dum-E answer; records every read, has no write"""
    def __init__(self, answer=None):
        self.calls, self.answer = [], answer

    def __call__(self, repo, branch):
        self.calls.append((repo, branch))
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is not None:
            return self.answer(repo, branch) if callable(self.answer) else self.answer
        return {"status": "done", "detail": {"ref": branch, "sha": BH}}


def stage1(t, branch=True):
    r = {"row": int(t), "stage": 1, "stage_numbering": 2}
    if branch:
        r["gate_results"] = PASS_GR
    return r


def drive(rows, source, repos=None, tickets=("1",), apply=False, strip_reader=False):
    """-> (rc, out rows, seen run_kv kwargs, stdout): main_kv for real; run_kv is wrapped only to record what it is handed"""
    d = tempfile.mkdtemp()
    paths = {}
    data = dict(DATA, queue=list(tickets), claims={t: ["x"] for t in tickets}, deps={t: [] for t in tickets}, files={t: ["%s.py" % t for _ in (0,)] for t in tickets},
                bodies={t: "body" for t in tickets}, stamps={t: "current" for t in tickets}, adds={t: [] for t in tickets})
    for k in pickup_path.INPUTS:
        v = data.get(k)
        if k == "repos":
            v = repos
        if v is not None:
            paths[k] = os.path.join(d, k + ".json")
            with open(paths[k], "w") as fh:
                json.dump(v, fh)
    a = pickup_path.argparse.Namespace(db=None, submit=False, controls=None, apply=apply, head=HEAD, quote=QUOTE, actor="relay", when=None, tickets=list(tickets), repo=".",
                                       **{k: paths.get(k) for k in pickup_path.INPUTS})
    seen, got = {}, {}
    real = pickup_path.run_kv

    def spy(*args, **kw):
        seen.update(kw)
        if strip_reader:      # the code as it was before row 2333: run_kv is handed no reader
            kw.pop("head_reader", None)
        got["out"] = real(*args, **kw)
        return got["out"]
    kvl = FakeKV(rows)
    with mock.patch.object(kv_ledger, "open_live", lambda by=None: kvl), \
            mock.patch.object(pickup_path.ctl_mod, "pause_view", lambda ctl, name: ("run", [])), \
            mock.patch.object(head_source, "live_reader", lambda wo=None: source), \
            mock.patch.object(pickup_path, "run_kv", spy), \
            mock.patch("sys.stdout", new=io.StringIO()) as so:
        rc = pickup_path.main_kv(a)
    return rc, (got.get("out") or {}).get("rows", []), seen, so.getvalue()


def untimed(x):      # the pickup record carries the wall clock
    if isinstance(x, dict):
        return {k: untimed(v) for k, v in x.items() if k != "time"}
    return [untimed(v) for v in x] if isinstance(x, list) else x


def failing(row, check):
    return [x for x in row["check"]["failing"] if x["check"] == check]


class Defect2333(unittest.TestCase):
    def test_main_kv_passes_a_head_reader_to_run_kv(self):      # AP1
        src = Source()
        rc, out, seen, _ = drive({"1": stage1("1")}, src)
        self.assertIn("head_reader", seen)
        self.assertTrue(callable(seen["head_reader"]))
        self.assertIn(rc, (0, 1, 2))      # main_kv ran to the end (a blocked row exits non-zero)

    def test_a_stage_1_row_with_a_branch_is_checked_on_its_branch_head(self):      # AP2
        src = Source()
        rc, out, seen, _ = drive({"1": stage1("1")}, src)
        self.assertEqual(src.calls, [(head_source.DEFAULT_REPO, "row-1")])      # 1 read of the branch head
        r = out[0]
        self.assertEqual(r["facts"]["branch"], "row-1")
        self.assertEqual(r["check"]["branch_head"], BH)
        self.assertEqual(r["check"]["head"], BH)      # the check head is the branch head, not the main sha
        self.assertNotEqual(r["check"]["head"], HEAD)

    def test_repos_file_reads_each_row_from_its_repo_and_an_untold_row_is_not_checked(self):      # AP3
        src = Source()
        rows = {t: stage1(t) for t in ("1", "2", "3")}
        rc, out, seen, _ = drive(rows, src, repos={"1": REPO_A, "2": REPO_B}, tickets=("1", "2", "3"))
        by = {r["ticket"]: r for r in out}
        self.assertEqual(sorted(src.calls), [("insyncalan/bifrost-2.0", "row-1"), ("insyncalan/clark", "row-2")])      # 2 reads, each in its own repo; none for row 3
        self.assertEqual(by["1"]["check"]["head"], BH)
        self.assertEqual(by["2"]["check"]["head"], BH)
        f = failing(by["3"], "branch_head")
        self.assertEqual(len(f), 1)
        self.assertIn("not checked", f[0]["why"].lower())
        self.assertEqual(by["3"]["action"], "skip")      # 0 moves for that row
        self.assertNotEqual(by["3"]["check"]["result"], "pass")

    def test_an_unreadable_head_is_not_checked_not_a_pass(self):      # AP4
        for answer in (RuntimeError("boom"), {"status": "error", "detail": {}}, {"status": "done", "detail": {"sha": None}}):
            src = Source(answer=answer)
            rc, out, seen, _ = drive({"1": stage1("1")}, src)
            f = failing(out[0], "branch_head")
            self.assertEqual(len(f), 1, answer)
            self.assertIn("not checked", f[0]["why"].lower())
            self.assertNotEqual(out[0]["check"]["result"], "pass")      # 0 passes
            self.assertEqual(out[0]["action"], "skip")
        # the other rows are unaffected: row 2 reads fine while row 1 raises
        src = Source(answer=lambda repo, branch: (_ for _ in ()).throw(RuntimeError("x")) if branch == "row-1" else {"status": "done", "detail": {"ref": branch, "sha": BH}})
        rc, out, seen, _ = drive({"1": stage1("1"), "2": stage1("2")}, src, tickets=("1", "2"))
        by = {r["ticket"]: r for r in out}
        self.assertEqual(len(failing(by["1"], "branch_head")), 1)
        self.assertEqual(failing(by["2"], "branch_head"), [])
        self.assertEqual(by["2"]["check"]["head"], BH)

    def test_a_row_without_a_branch_is_unchanged(self):      # AP6
        src = Source()
        rc, out, seen, _ = drive({"1": stage1("1", branch=False)}, src)
        self.assertEqual(src.calls, [])      # 0 reads
        r = out[0]
        self.assertNotIn("branch", r["facts"])
        self.assertEqual(failing(r, "branch_head"), [])
        self.assertNotIn("branch_head", r["check"])
        # same result as before this change: the run with run_kv handed no reader at all
        _, before, _, _ = drive({"1": stage1("1", branch=False)}, Source(), strip_reader=True)
        self.assertEqual(untimed(out), untimed(before))


if __name__ == "__main__":
    unittest.main()
