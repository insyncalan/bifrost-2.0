"""Row 2175 (Bifrost 2.0 defect): a deps input nested 991 levels deep moved a row and then the final print(json.dumps(out)) raised RecursionError (a crash after a write: nobody could tell what was moved).
Now (tools/pickup_path.py): an input over the depth limit (MAX_DEPTH, 200 since row 2164, well below the interpreter limit) is NOT CHECKED for that input only: it is read as unreadable BEFORE any row is planned, the other inputs are still read and reported;
the final print is wrapped: a print error says NOT CHECKED, lists the moves already made (ticket and stage move) and exits 2.
Fixtures only: tmp files, a recording mover, a fake Dum-E client; no KV, no network, no live tower."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_path  # noqa: E402
from tests.derived_pins import frozen_sha  # noqa: E402
from tests.test_entry_facts_queue_rows import HEAD, data, kvrows  # noqa: E402

DEEP = 991


def nested(n):
    return "[" * n + "]" * n


def over_limit():
    """A depth past the running interpreter's recursion limit (LIMIT = sys.getrecursionlimit(), 1000 on CPython 3.12, larger or C-stack bound on others): json.dumps must exceed it on ANY CPython."""
    return sys.getrecursionlimit() + 100


def deep_list(n):
    v = []
    for _ in range(n - 1):
        v = [v]
    return v


def run_apply(inputs_data, deep=(), stages=None, tickets=("1", "2")):
    """kv_run with --apply on, the inputs as files (a key in `deep` holds a 991-level nest), a recording mover and a fake client -> (out, mover calls)."""
    tmp = tempfile.mkdtemp()
    inputs = {}
    for k, v in inputs_data.items():
        inputs[k] = os.path.join(tmp, k + ".json")
        with open(inputs[k], "w") as f:
            f.write(nested(DEEP) if k in deep else json.dumps(v))
    calls = []

    def mover(t, step, cmd, reason, fields=None):
        calls.append(t)
        return {"frm": 1, "to": 2, "applied": True, "rev": 1}
    out = pickup_path.kv_run(kvrows(stages or {"1": 1, "2": 1}), [], list(tickets), HEAD, "go", inputs, now=0, apply=True, client=lambda op, a, k, repo=None: {"status": "done"}, mover=mover)
    return out, calls


def good():
    return dict(data(["1", "2"], {"1": ["a.py"], "2": ["b.py"]}, open_prs={}), repos={"1": "insyncalan/bifrost-2.0", "2": "insyncalan/bifrost-2.0"}, heads={"insyncalan/bifrost-2.0": HEAD})      # row 2171 AP3: no default repo


def text(row):
    return " | ".join(row.get("not_checked") or []) + " | " + row.get("skipped", "")


class TooDeep(unittest.TestCase):
    def test_a_too_deep_input_is_not_checked_before_any_move(self):      # AP1: 1 input of 991 levels, 1 NOT CHECKED, 0 moves
        out, calls = run_apply(good(), deep=("deps",))
        self.assertEqual(calls, [])
        self.assertEqual([r["action"] for r in out["rows"]], ["skip", "skip"])
        self.assertTrue(all("moved" not in r for r in out["rows"]))
        hits = [x for r in out["rows"] for x in r.get("not_checked") or [] if "deps" in x]
        self.assertTrue(hits and all("NOT CHECKED" in x and "nested deeper than %d" % pickup_path.MAX_DEPTH in x for x in hits), hits)
        self.assertEqual(pickup_path.kv_exit(out), 2)

    def test_a_too_deep_input_does_not_hide_the_others(self):      # AP5: 2 inputs (1 too deep, 1 normal), 1 NOT CHECKED, 1 read
        out, calls = run_apply(good(), deep=("claims",))
        row = out["rows"][0]
        self.assertEqual(calls, [])
        self.assertEqual(row["facts"]["files"], ["a.py"])      # the normal input (files) was read and reported
        self.assertTrue(any("NOT CHECKED" in x and "claims" in x for x in row.get("not_checked") or []), row.get("not_checked"))
        self.assertFalse(any("NOT CHECKED" in x and "files" in x for x in row.get("not_checked") or []), row.get("not_checked"))

    def test_the_whole_run_does_not_abort_on_one_too_deep_input(self):      # AP5, sqlite path too: the loader is shared
        tmp = tempfile.mkdtemp()
        p = os.path.join(tmp, "x.json")
        with open(p, "w") as f:
            f.write(nested(DEEP))
        got = pickup_path.load_inputs({"deps": p, "claims": None})
        self.assertEqual(got["claims"], None)
        self.assertNotIn("not checked", str(got["deps"]).lower() + "x")      # a marker, not an exception
        self.assertIsInstance(got["deps"], pickup_path.TooDeepInput)


class Print(unittest.TestCase):
    def main_with(self, out, patch_dumps=None):
        argv = ["--kv", "1", "2", "--quote", "go", "--head", HEAD, "--controls", tempfile.mkdtemp()]
        o, e = io.StringIO(), io.StringIO()
        with mock.patch.object(pickup_path.ctl_mod, "pause_view", lambda c, n: ("run", [])), \
                mock.patch.object(pickup_path, "run_kv", lambda *a, **k: out), \
                mock.patch("bifrost.kv_ledger.open_live", lambda by=None: mock.Mock()), redirect_stdout(o), redirect_stderr(e):
            rc = pickup_path.main(argv)
        return rc, o.getvalue(), e.getvalue()

    def run_main_forcing_recursion(self, out):
        """main_with(out); if this interpreter does NOT raise RecursionError on the over-limit nest (LIMIT = sys.getrecursionlimit(), C stack larger than the limit), fall back to a json.dumps that raises it."""
        try:
            json.dumps(out, indent=1, sort_keys=True)
        except RecursionError:
            return self.main_with(out)
        with mock.patch.object(pickup_path.json, "dumps", side_effect=RecursionError):
            return self.main_with(out)

    def moved_out(self):
        out, _ = run_apply(good())
        self.assertEqual([r.get("moved", {}).get("to") for r in out["rows"]][:1], [2])
        return out

    def test_a_print_error_lists_the_moves_already_made(self):      # AP2: 1 print error, 1 NOT CHECKED line listing 1 move, rc 2
        out = self.moved_out()
        out["rows"] = out["rows"][:1]
        out["deep"] = deep_list(over_limit())      # deeper than sys.getrecursionlimit(): json.dumps raises RecursionError on it
        rc, so, se = self.run_main_forcing_recursion(out)
        self.assertEqual(rc, 2)
        lines = [x for x in (so + se).splitlines() if x.strip()]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("NOT CHECKED"), lines)
        self.assertIn("ticket 1", lines[0])
        self.assertIn("1 -> 2", lines[0])
        self.assertNotIn("Traceback", so + se)

    def test_a_dry_run_print_error_says_no_moves(self):
        out = {"head": HEAD, "applied": False, "rows": [{"ticket": "1", "action": "pick"}], "deep": deep_list(over_limit())}
        rc, so, se = self.run_main_forcing_recursion(out)
        self.assertEqual(rc, 2)
        self.assertIn("no moves", so + se)

    def test_a_normal_input_still_plans_and_prints(self):      # AP3: 1 normal input, same output as before
        out = self.moved_out()
        rc, so, se = self.main_with(out)
        self.assertEqual(so, json.dumps(out, indent=1, sort_keys=True) + "\n")
        self.assertEqual(rc, pickup_path.kv_exit(out))
        self.assertEqual([r["action"] for r in out["rows"]], ["pick", "pick"])
        out2, calls = run_apply(good())
        self.assertEqual(calls, ["1", "2"])


class Pin(unittest.TestCase):
    def test_the_pin_is_not_changed_without_an_approval(self):      # AP4: the pin of tools/pickup_path.py is the sha of the file; a code change moves it, and the pin file changes only with a stamped approval from Alan BEFORE the push
        with open(os.path.join(ROOT, "tools", "pickup_path.py"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), frozen_sha("tools/pickup_path.py"))


if __name__ == "__main__":
    unittest.main()
