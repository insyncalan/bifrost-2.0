"""clark-plan #2147: Live.doc of tools/pickup_inputs.py bounds the stdout of the Dum-E store read.
Stdout longer than 8388608 bytes (measured as len(r.stdout.encode()), the UTF-8 bytes of the text-mode string) gives None before json.loads; nothing is streamed.
Nothing real is run: subprocess.run is patched with a fake result.
LIMIT: sweep_comments.py is not on main (row 2144); the AP4 test uses the real module when it can be imported and otherwise a stub of its documented build(tickets, doc) contract. Re-run AP4 once row 2144 is merged.
LIMIT: the real size of a stored document and a live store read are NOT CHECKED."""
import ast
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402

CAP = 8388608


def doc_of_size(n):
    """a JSON object document whose text is exactly n bytes"""
    head, tail = '{"body": "', '"}'
    s = head + "a" * (n - len(head) - len(tail)) + tail
    assert len(s.encode()) == n
    return s


class Reader:
    def __init__(self, text):
        self.d = tempfile.TemporaryDirectory()
        self.addr = self.d.name
        with open(os.path.join(self.addr, "dume_store.py"), "w"):
            pass
        self.live = pi.Live(wo=self.addr)
        self.run = mock.patch.object(pi.subprocess, "run", return_value=types.SimpleNamespace(stdout=text, returncode=0))

    def __enter__(self):
        self.mrun = self.run.start()
        return self

    def __exit__(self, *a):
        self.run.stop()
        self.d.cleanup()


class Defect2147(unittest.TestCase):
    def test_a_document_just_under_the_cap_still_reads(self):
        with Reader(doc_of_size(CAP)) as r:
            got = r.live.doc("7")
        self.assertTrue(isinstance(got, dict), "at the cap must still read")
        self.assertEqual(len(got["body"]), CAP - len('{"body": "') - len('"}'))

    def test_a_document_over_the_cap_reads_none(self):
        real = json.loads
        with Reader(doc_of_size(CAP + 1)) as r, mock.patch.object(pi.json, "loads", side_effect=real) as lo:
            got = r.live.doc("7")
        self.assertTrue(got is None, "over the cap must read None")
        self.assertEqual(lo.call_count, 0)
        with Reader(doc_of_size(CAP)) as r, mock.patch.object(pi.json, "loads", side_effect=real) as lo:
            self.assertTrue(r.live.doc("7") is not None)
        self.assertEqual(lo.call_count, 1)

    def test_pickup_inputs_report_not_checked_for_an_oversized_document(self):
        class Src(pi.Live):
            def rows(self):
                return {}

            def pr_list(self, repo):
                return {"complete": True, "prs": []}

        with Reader(doc_of_size(CAP + 1)) as r:
            src = Src(wo=r.addr)
            files, notes = pi.build(["7"], {}, src, {"bifrost": None, "clark": None})
        self.assertIn("NOT CHECKED: no stored copy of ticket 7", notes)
        self.assertNotIn("7", files["bodies"])
        self.assertNotIn("7", files["stamps"])

    def test_sweep_comments_reports_not_checked_for_an_oversized_document(self):
        try:
            import sweep_comments as sc
            build = sc.build
            self.real_module = True
        except Exception:      # row 2144 not merged: stub of the documented contract (None from the reader = NOT CHECKED, never a pass)
            def build(tickets, doc):
                got, lines = {}, []
                for t in tickets:
                    if doc(t) is None:
                        lines.append("NOT CHECKED: ticket %s: no stored copy of the ticket" % t)
                    else:
                        got[t] = []
                return got, lines
        with Reader(doc_of_size(CAP + 1)) as r:
            got, lines = build(["7"], r.live.doc)
        self.assertEqual(got, {})
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 7"))

    def test_the_bound_adds_no_subprocess_and_no_write(self):
        with open(os.path.join(ROOT, "tools", "pickup_inputs.py")) as f:
            src = f.read()
        fn = [n for c in ast.walk(ast.parse(src)) if isinstance(c, ast.ClassDef) and c.name == "Live" for n in c.body if isinstance(n, ast.FunctionDef) and n.name == "doc"][0]
        calls = [ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)]
        self.assertEqual(calls.count("subprocess.run"), 1)
        self.assertEqual([c for c in calls if c.startswith(("subprocess.", "os.system", "os.popen"))], ["subprocess.run"])
        for bad in ("open", "write", "os.remove", "os.rename", "shutil", "Popen", "write_text", "write_bytes"):
            self.assertFalse([c for c in calls if bad in c], bad)


if __name__ == "__main__":
    unittest.main()
