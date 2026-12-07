"""Defect 2150: tools/exit_facts_run.py guards (symlink, directory, failed or blank body, unsafe ticket names, empty flags).
Fixtures only: temp folders, an injected runner, a stub dume_store.py. No ~/wo/state, no network, no KV, no Dum-E."""
import json
import os
import sys
import tempfile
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
        with open(os.path.join(self.d, "exit-bodies.json")) as f:
            self.assertEqual(json.load(f), {})

    def test_a_blank_body_is_not_written(self):      # AP4
        self.facts("2150", "2151")
        for body in ("", "  \n\t "):
            self._env("STORE_BODY", body)
            rc, lines = self.go()
            self.assertEqual(len([l for l in lines if l.startswith("NOT CHECKED: 215")]), 2, lines)
            with open(os.path.join(self.d, "exit-bodies.json")) as f:
                self.assertEqual(json.load(f), {})

    def test_a_non_digit_ticket_is_not_checked_and_argv_has_dashdash(self):      # AP5
        bad = ["-x", "--help", "..", "12.5", "row-12"]
        self.facts("2150", *bad)
        rc, lines = self.go()
        self.assertEqual(self.store_calls(), [["get", "--", "2150"]])
        for t in bad:
            self.assertTrue(any(l.startswith("NOT CHECKED: %s:" % t) for l in lines), (t, lines))
        with open(os.path.join(self.d, "exit-bodies.json")) as f:
            self.assertEqual(json.load(f), {"2150": "Row body"})

    def test_an_empty_bodies_or_mirror_is_refused(self):      # AP6
        self.facts("2150")
        for flag in ("--bodies", "--mirror"):
            rc, lines = self.go(flag, "")
            self.assertEqual(rc, 2, (flag, lines))
            self.assertTrue(any(l.startswith("REFUSED") and flag in l for l in lines), (flag, lines))
        self.assertEqual(self.store_calls(), [])


if __name__ == "__main__":
    unittest.main()
