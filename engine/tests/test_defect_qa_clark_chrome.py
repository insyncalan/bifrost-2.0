"""P0 (Wanda WO-M74440): tools/qa_server/qa_run.sh --clark runs the clark tests under `env -i`, so CLARK_CHROME never reached them and the Chrome tests of clark rows (2397, 2403, 1366) gave no QA facts.
C1 an executable file named by CLARK_CHROME reaches dev/run_tests.py (clark mode); C2 unset, a missing path and a path that is not an executable file are not passed (the name is absent, never empty or guessed);
C3 nothing else rides along (a planted token stays out); C4 the bifrost layout keeps its 5-name allowlist (CLARK_CHROME is not passed to engine/tests runs: pinned by test_sa_qa_env_scrub too).
Offline, on the fixtures of test_w5_5i_qa_run_clark."""
import os
import stat
import unittest

import test_w5_5c_qa_run_script as c
import test_w5_5i_qa_run_clark as k

SEEN = '''import os, subprocess, sys
a = [x for x in sys.argv[1:] if not x.startswith("--")]
open("../env_seen.log", "a").write("CHROME=%s TOKEN=%s\\n" % (os.environ.get("CLARK_CHROME", "<absent>"), os.environ.get("GH_TOKEN", "<absent>")))
sys.exit(subprocess.call([sys.executable, "-m", "unittest", a[0][:-3]], cwd="tests"))
'''


class ClarkChrome(unittest.TestCase):
    setUpClass = classmethod(k.Clark.setUpClass.__func__)
    tearDownClass = classmethod(k.Clark.tearDownClass.__func__)
    repo = k.Clark.repo
    qa = k.Clark.qa

    def seen(self, name, **env):
        files = dict(k.BASE_FILES, **{"dev/run_tests.py": SEEN})
        repo, base, head = self.repo(name, {"tests/test_a.py": c.TWO + "\n# changed\n"}, base_files=files)
        old = {n: os.environ.get(n) for n in env}
        try:
            for n, v in env.items():
                os.environ.pop(n, None) if v is None else os.environ.__setitem__(n, v)
            rc, out = self.qa(repo, base, head)
        finally:
            for n, v in old.items():
                os.environ.pop(n, None) if v is None else os.environ.__setitem__(n, v)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(repo, "..", "env_seen.log")) as fh:
            return fh.read().strip().splitlines()[-1]

    def test_c1_an_executable_clark_chrome_reaches_the_clark_tests(self):
        chrome = os.path.join(self.tmp.name, "chrome")
        with open(chrome, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(chrome, 0o755)
        self.assertEqual(self.seen("c1", CLARK_CHROME=chrome, GH_TOKEN="ghp_planted"), "CHROME=%s TOKEN=<absent>" % chrome)      # c3: the token stays out

    def test_c2_unset_missing_or_not_executable_is_absent(self):
        plain = os.path.join(self.tmp.name, "plain.txt")
        with open(plain, "w") as fh:
            fh.write("x")
        os.chmod(plain, stat.S_IRUSR | stat.S_IWUSR)
        for i, v in enumerate((None, os.path.join(self.tmp.name, "nope"), plain, self.tmp.name)):
            self.assertEqual(self.seen("c2_%d" % i, CLARK_CHROME=v, GH_TOKEN=None), "CHROME=<absent> TOKEN=<absent>", v)


if __name__ == "__main__":
    unittest.main()
