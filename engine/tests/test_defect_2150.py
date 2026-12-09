"""Defect 2150: tools/exit_facts_run.py guards (symlink, directory, failed or blank body, unsafe ticket names, empty flags).
Fixtures only: temp folders, an injected runner, a stub dume_store.py. No ~/wo/state, no network, no KV, no Dum-E."""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import exit_facts_run  # noqa: E402

STORE = '''import json, os, sys
with open(os.environ["STORE_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
print(json.dumps({"body": os.environ.get("STORE_BODY", "Row body")}))
sys.exit(int(os.environ.get("STORE_RC", "0")))
'''


def bodies_only(path):
    """row 2208: the bodies file is {"version", "written", "bodies"}; a file object over the "bodies" part, the shape these tests always read"""
    with open(path) as fh:
        return io.StringIO(json.dumps(json.load(fh)["bodies"]))


def ok_run(argv, timeout, env):
    return 0, ""


class Guards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.wo = os.path.join(self.d, "wo")
        self.gh = os.path.join(self.d, "gh")
        self.log = os.path.join(self.d, "store.log")
        os.makedirs(self.wo)
        os.makedirs(self.gh)
        with open(os.path.join(self.wo, "dume_store.py"), "w") as f:
            f.write(STORE)
        for k, v in (("STORE_LOG", self.log), ("STORE_RC", "0"), ("STORE_BODY", "Row body")):
            self._env(k, v)
        self.victim = os.path.join(self.d, "victim.txt")
        with open(self.victim, "w") as f:
            pass

    def _env(self, k, v):
        old = os.environ.get(k)
        os.environ[k] = v
        self.addCleanup(lambda: os.environ.__setitem__(k, old) if old is not None else os.environ.pop(k, None))

    def facts(self, *names):
        for n in names:
            with open(os.path.join(self.gh, "%s-aaaaaaaa.json" % n), "w") as f:
                f.write("{}")

    def go(self, *extra, apply=True):
        lines = []
        args = ["--state-dir", self.d, "--runlog", os.path.join(self.d, "r.jsonl"), "--db", os.path.join(self.d, "l.db"),
                "--gh-facts-dir", self.gh, "--wo-dir", self.wo] + list(extra) + (["--apply"] if apply else [])
        rc = exit_facts_run.main(args, run=ok_run, out=lines.append)
        return rc, lines

    def store_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(ln) for ln in f if ln.strip()]

    def test_a_symlink_is_not_followed(self):      # AP1
        self.facts("2150")
        tmp = os.path.join(self.d, "exit-bodies.json.tmp")
        os.symlink(self.victim, tmp)
        rc, lines = self.go()
        self.assertEqual(rc, 2, lines)
        self.assertEqual(os.path.getsize(self.victim), 0)
        self.assertTrue(os.path.islink(tmp))
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines), lines)
        os.unlink(tmp)
        os.symlink(self.victim, os.path.join(self.d, "exit-bodies.json"))
        rc, lines = self.go()
        self.assertEqual(rc, 2, lines)
        self.assertEqual(os.path.getsize(self.victim), 0)
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines), lines)

    def test_a_directory_is_not_checked_exit_2(self):      # AP2
        self.facts("2150")
        for name in ("exit-bodies.json", "exit-facts-run.lock"):
            p = os.path.join(self.d, name)
            if os.path.exists(p):
                os.unlink(p)
            os.mkdir(p)
            rc, lines = self.go()
            self.assertEqual(rc, 2, (name, lines))
            self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines), (name, lines))
            self.assertFalse(any("Traceback" in l for l in lines), lines)
            os.rmdir(p)

    def test_a_failed_dume_store_is_not_checked(self):      # AP3
        self.facts("2150")
        self._env("STORE_RC", "3")
        rc, lines = self.go()
        self.assertEqual(len(self.store_calls()), 1)
        self.assertTrue(any(l.startswith("NOT CHECKED: 2150") for l in lines), lines)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))      # row 2284: no body read, no file written

    def test_a_blank_body_is_not_written(self):      # AP4
        self.facts("2150", "2151")
        for body in ("", "  \n\t "):
            self._env("STORE_BODY", body)
            rc, lines = self.go()
            self.assertEqual(len([l for l in lines if l.startswith("NOT CHECKED: 215")]), 2, lines)
            self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))      # row 2284: no body read, no file written

    def test_a_non_digit_ticket_is_not_checked_and_argv_has_dashdash(self):      # AP5
        bad = ["-x", "--help", "..", "12.5", "row-12"]
        self.facts("2150", *bad)
        rc, lines = self.go()
        self.assertEqual(self.store_calls(), [["get", "--", "2150"]])
        for t in bad:
            self.assertTrue(any(l.startswith("NOT CHECKED: %s:" % t) for l in lines), (t, lines))
        with bodies_only(os.path.join(self.d, "exit-bodies.json")) as f:
            self.assertEqual(json.load(f), {"2150": "Row body"})

    def test_an_empty_bodies_or_mirror_is_refused(self):      # AP6
        self.facts("2150")
        for flag in ("--bodies", "--mirror"):
            rc, lines = self.go(flag, "")
            self.assertEqual(rc, 2, (flag, lines))
            self.assertTrue(any(l.startswith("REFUSED") and flag in l for l in lines), (flag, lines))
        self.assertEqual(self.store_calls(), [])

    def go_timed(self, *extra):
        """run main() in a thread; a hang (a FIFO open) fails the test instead of the suite"""
        box = {}
        t = threading.Thread(target=lambda: box.update(r=self.go(*extra)), daemon=True)
        t.start()
        t.join(5)
        if t.is_alive():
            for n in ("exit-facts-run.lock", "exit-bodies.json", "exit-bodies.json.tmp"):      # release a blocked open
                try:
                    fd = os.open(os.path.join(self.d, n), os.O_RDONLY | os.O_NONBLOCK)
                    os.close(fd)
                except OSError:
                    pass
            t.join(2)
            self.fail("the run hung on a FIFO")
        return box["r"]

    def test_a_fifo_is_not_checked_and_never_blocks(self):      # read bug 1
        self.facts("2150")
        for name in ("exit-facts-run.lock", "exit-bodies.json", "exit-bodies.json.tmp"):
            p = os.path.join(self.d, name)
            os.mkfifo(p)
            rc, lines = self.go_timed()
            self.assertEqual(rc, 2, (name, lines))
            self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines), (name, lines))
            if name != "exit-bodies.json.tmp":      # the temp is only met after the bodies are read
                self.assertEqual(self.store_calls(), [], name)
            os.unlink(p)

    def test_a_stale_temp_file_is_removed_a_fresh_one_or_a_link_is_not(self):      # read bug 2
        self.facts("2150")
        tmp = os.path.join(self.d, "exit-bodies.json.tmp")
        with open(tmp, "w") as f:
            f.write("old")
        old = time.time() - exit_facts_run.STALE_TMP_SECONDS - 60
        os.utime(tmp, (old, old))
        rc, lines = self.go()
        self.assertFalse(os.path.exists(tmp))
        with bodies_only(os.path.join(self.d, "exit-bodies.json")) as f:
            self.assertEqual(json.load(f), {"2150": "Row body"})
        os.unlink(os.path.join(self.d, "exit-bodies.json"))
        with open(tmp, "w") as f:
            f.write("fresh")
        rc, lines = self.go()
        self.assertEqual(rc, 2, lines)
        self.assertTrue(os.path.exists(tmp))
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))
        os.unlink(tmp)
        os.symlink(self.victim, tmp)
        os.utime(tmp, (old, old), follow_symlinks=False)
        rc, lines = self.go()
        self.assertEqual(rc, 2, lines)
        self.assertTrue(os.path.islink(tmp))
        self.assertEqual(os.path.getsize(self.victim), 0)

    def test_a_zero_width_only_body_is_blank(self):      # read bug 3
        self.facts("2150")
        for body in ("\u200b", " \u200b\ufeff\n\u2060 "):
            self._env("STORE_BODY", body)
            rc, lines = self.go()
            self.assertTrue(any(l.startswith("NOT CHECKED: 2150") for l in lines), lines)
            self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))      # row 2284: no body read, no file written


if __name__ == "__main__":
    unittest.main()
