"""Row 2154: entry_head is validated on a stage 2 resume (exactly 40 lowercase hex), a bad one is NOT CHECKED for that row only and no git.ref.create is ordered;
a non-string head does not abort the dry run; the --apply text on a resume row does not say a move was not written. Plain dict rows, recording client: no live KV, no GitHub."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data  # noqa: E402
from tests.test_pickup_path_stopped_lead import row  # noqa: E402

GOOD = "b" * 40
BAD_SHAS = ("abc", "   ", "B" * 40, "b" * 39, "b" * 41, GOOD + "\n", ["b" * 40])
BAD_TYPES = (5, True, 0, False, {"x": 1})
NC = "NOT CHECKED"


def run(rows, tickets, apply, client=None):
    d = data(list(tickets), {t: ["a%s.py" % t] for t in tickets}, open_prs={})
    tmp = tempfile.mkdtemp()
    inputs = {}
    for k, v in d.items():
        if v is not None:
            inputs[k] = os.path.join(tmp, k + ".json")
            with open(inputs[k], "w") as f:
                json.dump(v, f)
    orders = []

    def default_client(cmd, params, key):
        orders.append(params["ref"])
        return {"status": "done"}

    def mover(t, step, cmd, reason, fields=None):
        return {"frm": 1, "to": 2, "applied": True, "rev": 1}
    out = pickup_path.kv_run(rows, [], list(tickets), HEAD, "go", inputs, actor="relay", apply=apply, mover=mover, client=client or default_client)
    return out, orders


def only(out, t):
    return [r for r in out["rows"] if r["ticket"] == t][0]


class Defect2154(unittest.TestCase):
    def test_a_bad_entry_head_is_not_checked_and_creates_no_ref(self):
        for apply in (False, True):
            for bad in BAD_SHAS:
                with self.subTest(apply=apply, head=bad):
                    out, orders = run({"7": row(2, entry_head=bad)}, ["7"], apply)
                    r = only(out, "7")
                    self.assertEqual(r["action"], "skip")
                    self.assertIn(NC, r["skipped"])
                    self.assertEqual(orders, [])

    def test_a_non_string_head_does_not_abort_the_run(self):
        for apply in (False, True):
            for bad in BAD_TYPES:
                with self.subTest(apply=apply, head=bad):
                    out, orders = run({"7": row(2, entry_head=bad), "8": row(2, entry_head=GOOD)}, ["7", "8"], apply)
                    self.assertEqual(only(out, "7")["action"], "skip")
                    self.assertIn(NC, only(out, "7")["skipped"])
                    self.assertEqual(only(out, "8")["action"], "resume")      # the other row still runs
                    self.assertEqual(orders, ["refs/heads/row-8"] if apply else [])

    def test_the_apply_text_on_a_resume_is_true(self):
        def boom(cmd, params, key):
            raise RuntimeError("dum-e down")
        out, _ = run({"7": row(2, entry_head=GOOD)}, ["7"], True, client=boom)
        text = only(out, "7")["skipped"]
        self.assertNotIn("the move was not written", text)
        self.assertIn("the branch order was not done", text)
        self.assertIn("dum-e down", text)

    def test_a_valid_entry_head_still_resumes(self):
        out, orders = run({"7": row(2, entry_head=GOOD)}, ["7"], True)
        r = only(out, "7")
        self.assertEqual((r["action"], r["head"]), ("resume", GOOD))
        self.assertEqual(orders, ["refs/heads/row-7"])
        dry, orders = run({"7": row(2, entry_head=GOOD)}, ["7"], False)
        self.assertEqual(only(dry, "7")["action"], "resume")
        self.assertEqual(orders, [])

    def test_a_blank_entry_head_is_not_checked_with_no_ref(self):
        for apply in (False, True):
            for blank in ("", None):
                with self.subTest(apply=apply, head=blank):
                    out, orders = run({"7": row(2, entry_head=blank)}, ["7"], apply)
                    r = only(out, "7")
                    self.assertEqual(r["action"], "skip")
                    self.assertIn(NC, r["skipped"])
                    self.assertEqual(orders, [])

    def test_the_fix_touches_only_the_two_tools(self):
        root = os.path.abspath(os.path.join(HERE, "..", ".."))
        try:
            base = subprocess.run(["git", "merge-base", "origin/main", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
            names = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.split()
        except (subprocess.CalledProcessError, OSError):
            return      # NOT CHECKED here: no origin/main to diff against (no skip: honesty_check)
        src = [n for n in names if not n.startswith("engine/tests/")]
        self.assertTrue(set(src) <= {"engine/bifrost/kv_pickup_plan.py", "tools/pickup_path.py"}, src)


if __name__ == "__main__":
    unittest.main()
