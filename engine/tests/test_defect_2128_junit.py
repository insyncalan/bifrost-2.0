"""Row 2128 follow-up: hostile junit.xml pinned on the branch-only path (row-N, injected head_reader) and the PR path, for tools/build_results.py (read_junit, build_results).
Each hostile file must give Cannot / NOT CHECKED, never a pass count, never a traceback, no entry. Temp dirs only; no GitHub, no live KV."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import GOOD, HEAD, SINCE  # noqa: E402
import build_results  # noqa: E402

LAUGHS = ('<?xml version="1.0"?>\n<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;"><!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;">]>\n'
          '<testsuites head="%s" ref="%s"><testsuite name="x">&lol3;</testsuite></testsuites>')
EXTERNAL = ('<?xml version="1.0"?>\n<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>\n<testsuites head="%s" ref="%s"><testsuite name="&x;"/></testsuites>')


def hostile(head, ref):
    """name -> bytes, for the given root head and ref"""
    good = n3a.junit_text(GOOD, head=head, ref=ref)
    return {
        "billion laughs": (LAUGHS % (head, ref)).encode(),
        "external entity": (EXTERNAL % (head, ref)).encode(),
        "non-UTF8 bytes": good.encode() + b"\xff\xfe\x80",
        "non-UTF8 latin-1 name": good.replace("test_one", "tést").encode("latin-1"),
        "deep nesting 5000": ('<testsuites head="%s" ref="%s">%s%s</testsuites>' % (head, ref, "<a>" * 5000, "</a>" * 5000)).encode(),
        "empty file": b"",
        "truncated xml": good.encode()[:len(good) // 2],
        "truncated in tag": good.encode()[:-3],
    }


class ReadJunitHostile(unittest.TestCase):
    def check(self, make_folder, call):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for name, data in hostile(HEAD, call["ref"]).items():
                folder = os.path.join(d, name.replace(" ", "_"))
                os.makedirs(os.path.join(folder, call["dir"]))
                with open(os.path.join(folder, call["dir"], "junit.xml"), "wb") as f:
                    f.write(data)
                with self.assertRaises(build_results.Cannot, msg=name):
                    build_results.read_junit(folder, call["ref"], HEAD)

    def test_pr_path_read_junit_raises_cannot(self):
        self.check(None, {"ref": n3a.PR, "dir": "%s-%s" % (n3a.PR, HEAD[:8])})

    def test_branch_path_read_junit_raises_cannot(self):
        self.check(None, {"ref": "row-10", "dir": "row-10-%s" % HEAD[:8]})


class AbsentRunsDir(unittest.TestCase):
    def test_an_absent_runs_dir_is_cannot_not_no_run_folder(self):      # Hawkeye 06:31: a wrong --runs path is NOT CHECKED, not 'no test ran'
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            gone = os.path.join(d, "nope")
            for ref in ("row-10", n3a.PR):
                with self.assertRaises(build_results.Cannot) as cm:
                    build_results.read_junit(gone, ref, HEAD)
                self.assertNotIsInstance(cm.exception, build_results.NoRunFolder)
                self.assertIn("does not exist", str(cm.exception))
            with self.assertRaises(build_results.NoRunFolder):      # the runs dir exists, the run folder does not: still no run
                build_results.read_junit(d, "row-10", HEAD)


class BuildResultsHostile(n3a.Base):
    def put(self, data, ref, pr):
        folder = os.path.join(self.runs, "%s-%s" % (ref, HEAD[:8]))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "junit.xml"), "wb") as f:
            f.write(data)

    def go(self, row):
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args()
        lines = []
        rc = build_results.main(argv, reader=lambda: ({"10": row}, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=lambda t, r: HEAD)
        return rc, lines

    def run_all(self, ref, row):
        for name, data in hostile(HEAD, ref).items():
            self.put(data, ref, None)
            rc, lines = self.go(row)
            self.assertEqual(rc, 2, (name, lines))
            nc = self.not_checked(lines)
            self.assertEqual(len(nc), 1, (name, lines))
            self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 10: junit file junit.xml: "), (name, nc))
            self.assertIn("entries=0", lines[-1], name)
            self.assertNotRegex(lines[-1], r"pass(ed)?=[1-9]", name)
            self.assertFalse([l for l in lines if "Traceback" in l or "crashed" in l], (name, lines))
            self.assertFalse(os.path.exists(self.out_path), name)

    def test_branch_only_path(self):
        self.run_all("row-10", {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": None, "gh_state": {}})

    def test_pr_path(self):
        self.run_all(n3a.PR, {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": n3a.PR, "gh_state": {"head_sha": HEAD}})


if __name__ == "__main__":
    unittest.main()
