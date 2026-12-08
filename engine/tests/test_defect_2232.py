"""Row 2232: tools/v3_acceptance_run.py reads --board-orders, --notifier and --messages only as an export object {"written_at": int epoch seconds, "rows": [...]}. The time is INSIDE the json (never the file mtime); older than 2 hours, missing, not an int, or in the future = NOT CHECKED, never a PASS.
Everything is injected: a stub KV that raises on any write, a stub event reader, temp files, a clock passed in (no sleep). No live KV, no stream, no Dum-E, no GitHub call."""
import contextlib
import importlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
from test_defect_2206 import KV, Stream, T, item, orders, store_doc, trail  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "v3_acceptance_run.py")
DOC = os.path.join(ROOT, "docs", "v3-acceptance-run.md")
NOW = 1800000000
FLAGS = (("board", "--board-orders"), ("notifier", "--notifier"), ("messages", "--messages"))


def tool():
    return importlib.import_module("v3_acceptance_run")


def export(rows, age=600):
    """the export object: written_at = NOW - age seconds"""
    return {"written_at": NOW - age, "rows": rows}


def good():
    return {"board": export(orders()), "notifier": export([]), "messages": export([])}


class Run2232(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def put(self, name, data, raw=False):
        p = os.path.join(self.tmp.name, name + ".json")
        with open(p, "w") as f:
            f.write(data if raw else json.dumps(data))
        return p

    def run_it(self, files=None, **docs):
        """-> (rc, output lines, paths). docs: board / notifier / messages = the json written to that file; files: a ready path per key"""
        d = good()
        d.update(docs)
        paths = {"items": self.put("items", store_doc([item()], fetched=0) | {"fetched_at": NOW - 60})}
        args = [T, "--items", paths["items"]]
        for k, flag in FLAGS:
            paths[k] = (files or {}).get(k) or self.put(k, d[k])
            args += [flag, paths[k]]
        out = []
        kv = KV({T: {"stage": 6, "stage_numbering": 2, "sub_state": None}})
        rc = tool().main(args, out=out.append, opener=lambda by: kv, reader=lambda: Stream(trail()), now=NOW)
        return rc, out, paths

    def test_a_stale_export_is_not_checked_for_each_flag(self):
        rc, out, _ = self.run_it()
        self.assertEqual(rc, 0, out)      # fresh (10 minutes), read as before
        for k, flag in FLAGS:
            rc, out, _ = self.run_it(**{k: export([] if k != "board" else orders(), age=3 * 3600)})
            self.assertEqual(rc, 2, (k, out))
            self.assertEqual(sum(x.startswith("NOT CHECKED") for x in out), 1, (k, out))
            self.assertTrue(any("NOT CHECKED" in x and "180 minutes" in x for x in out), (k, out))
            self.assertFalse(any(" PASS" in x for x in out), (k, out))
        # the message names the file by its flag
        rc, out, _ = self.run_it(notifier=export([], age=3 * 3600))
        self.assertTrue(any("notifier" in x and "--notifier" in x for x in out), out)
        # exactly at the limit is fresh, one second over is stale
        self.assertEqual(self.run_it(messages=export([], age=7200))[0], 0)
        self.assertEqual(self.run_it(messages=export([], age=7201))[0], 2)

    def test_a_stale_empty_export_cannot_pass_ap2(self):
        rc, out, _ = self.run_it(messages=export([], age=5 * 3600))
        self.assertEqual(rc, 2, out)
        self.assertFalse(any(x.startswith("AP2 PASS") for x in out), out)
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), out)
        rc, out, _ = self.run_it(messages=export([], age=60))
        self.assertEqual(rc, 0, out)
        self.assertTrue(any(x.startswith("AP2 PASS") for x in out), out)

    def test_a_missing_or_bad_written_at_is_not_checked_and_mtime_is_ignored(self):
        n = 0
        cases = {"no written_at": {"rows": []}, "string": {"written_at": str(NOW - 60), "rows": []}, "float": {"written_at": float(NOW - 60), "rows": []},
                 "bool": {"written_at": True, "rows": []}, "negative": {"written_at": -5, "rows": []}, "null": {"written_at": None, "rows": []}}
        for name, doc in cases.items():
            rc, out, _ = self.run_it(messages=doc)
            self.assertEqual(rc, 2, (name, out))
            self.assertTrue(any(x.startswith("NOT CHECKED") and "written_at" in x for x in out), (name, out))
            self.assertFalse(any(x.startswith("AP2 PASS") for x in out), (name, out))
            n += 1
        rc, out, _ = self.run_it(files={"messages": os.path.join(self.tmp.name, "nope.json")})
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), out)
        n += 1
        # a stale content with a fresh mtime is still stale; a fresh content with a stale mtime is still fresh
        stale = self.put("stale", export([], age=5 * 3600))
        os.utime(stale, (NOW, NOW))
        rc, out, _ = self.run_it(files={"messages": stale})
        self.assertEqual(rc, 2, out)
        n += 1
        fresh = self.put("fresh", export([], age=60))
        os.utime(fresh, (1000, 1000))
        rc, out, _ = self.run_it(files={"messages": fresh})
        self.assertEqual(rc, 0, out)
        n += 1
        self.assertEqual(n, 9)

    def test_a_future_written_at_is_not_checked(self):
        rc, out, _ = self.run_it(notifier=export([], age=-(10 * 60)))
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") and "future" in x for x in out), out)
        self.assertEqual(self.run_it(notifier=export([], age=-300))[0], 0)      # up to 5 minutes of clock skew is read
        self.assertEqual(self.run_it(notifier=export([], age=-301))[0], 2)

    def test_hostile_export_files_are_not_checked_without_a_crash(self):
        link = os.path.join(self.tmp.name, "link.json")
        os.symlink(self.put("real", export([])), link)
        d = os.path.join(self.tmp.name, "adir")
        os.mkdir(d)
        big = self.put("big", '{"written_at": %d, "rows": [%s]}' % (NOW - 60, ",".join(["0"] * (4 * 1024 * 1024))), raw=True)
        deep = self.put("deep", "[" * 100000 + "]" * 100000, raw=True)
        bad8 = os.path.join(self.tmp.name, "bad8.json")
        with open(bad8, "wb") as f:
            f.write(b'{"written_at": 1, "rows": ["\xff\xfe"]}')
        cases = {"not an object": self.put("list", [1, 2]), "rows not a list": self.put("rl", {"written_at": NOW - 60, "rows": {"a": 1}}),
                 "symlink": link, "directory": d, "over the limit": big, "deep list": deep, "invalid utf-8": bad8}
        self.assertTrue(os.path.getsize(big) > 8 * 1024 * 1024 - 1)
        for name, p in cases.items():
            for k, _ in FLAGS:
                try:
                    rc, out, _ = self.run_it(files={k: p})
                except Exception as e:      # noqa: BLE001  a traceback is the failure this test is for
                    self.fail("%s %s: raised %r" % (name, k, e))
                self.assertEqual(rc, 2, (name, k, out))
                self.assertTrue(any(x.startswith("NOT CHECKED") for x in out), (name, k, out))
                self.assertFalse(any(" PASS" in x and x.startswith("AP") and x.split()[0] in ("AP1", "AP2") for x in out), (name, k, out))

    def test_the_help_and_doc_name_the_written_at_form(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = tool().main(["-h"])
        self.assertEqual(rc, 2)
        h = " ".join(buf.getvalue().split())
        for flag in ("--board-orders", "--notifier", "--messages"):
            seg = h.split("options:", 1)[1].split(flag + " ", 1)[1].split(" --", 1)[0]
            self.assertIn("written_at", seg, flag)
            self.assertIn("rows", seg, flag)
        self.assertIn("2 hours", h)
        self.assertIn("NOT CHECKED", h)
        with open(DOC) as f:
            doc = f.read()
        self.assertTrue(any("written_at" in ln and "rows" in ln and "NOT CHECKED" in ln and "2 hours" in ln for ln in doc.splitlines()), "no doc line names the form")
        self.assertIn("exporter", doc)

    def test_the_tool_stays_read_only_and_a_failed_read_changes_nothing(self):
        with open(TOOL) as f:
            src = f.read()
        for bad in ("subprocess", "urllib", "requests", "O_WRONLY", "O_RDWR", "O_CREAT", "'w'", '"w"', "os.utime", "os.replace", "os.remove"):
            self.assertNotIn(bad, src)
        # a failed read leaves every input file as it was (bytes and mtime) and nothing new in the directory
        stale = self.put("stale_m", export([], age=5 * 3600))
        os.utime(stale, (123456, 123456))
        def snap(path):
            with open(path, "rb") as f:
                return f.read(), os.stat(path).st_mtime_ns
        before = snap(stale)
        rc, out, _ = self.run_it(files={"messages": stale})
        self.assertEqual(rc, 2, out)
        after_names = set(os.listdir(self.tmp.name)) - {"items.json", "board.json", "notifier.json"}
        self.assertEqual(after_names, {"stale_m.json"})
        self.assertEqual(before, snap(stale))
        # the --items rule is unchanged: 6 hours by the fetched_at inside
        for age, want in ((5 * 3600, 0), (7 * 3600, 2)):
            p = self.put("it%d" % age, {"fetched_at": NOW - age, "body": json.dumps([item()])})
            args = [T, "--items", p]
            for k, flag in FLAGS:
                args += [flag, self.put(k + str(age), good()[k])]
            o = []
            rc = tool().main(args, out=o.append, opener=lambda by: KV({T: {"stage": 6, "stage_numbering": 2, "sub_state": None}}), reader=lambda: Stream(trail()), now=NOW)
            self.assertEqual(rc, want, (age, o))


if __name__ == "__main__":
    unittest.main()
