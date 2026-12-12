"""Row 2127: the clone tools/junit_producer_cron.py hands to qa_run.sh keeps the merge-base of the head and main.
qa_run.sh stops with exit 2 `NOT_CHECKED no merge-base of the base and the head` (row 2181) when it finds none, so no junit.xml is written and the qa-failed marker is set
(seen on the tower for row 2127, head ab595847: a head that branched earlier than main's tip). The clone was fetched with --depth 1 for both tips, which has no common commit.
No network, no gh: the mirror is a real local bare git repo, the dume and gate calls are fakes (helpers of test_g11_qa_junit_producer)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, Args, Fake, row, q  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.x")


def git(*a, cwd=None):
    return subprocess.run(["git"] + list(a), cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


class CloneKeepsMergeBase(unittest.TestCase):
    def test_a_head_that_branched_before_main_moved_has_a_merge_base_in_the_clone(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        src, mirror, runs = (os.path.join(t.name, n) for n in ("src", "mirror", "runs"))
        os.makedirs(src)
        git("init", "-q", "-b", "main", cwd=src)

        def commit(name):
            Path(src, name).write_text(name)
            git("add", ".", cwd=src)
            git("commit", "-qm", name, cwd=src)
        commit("a"); commit("b")
        fork = git("rev-parse", "HEAD", cwd=src)
        git("checkout", "-q", "-b", "side", cwd=src)
        commit("s1"); commit("s2")
        head = git("rev-parse", "HEAD", cwd=src)
        git("checkout", "-q", "main", cwd=src)
        for n in ("m1", "m2", "m3"):
            commit(n)
        main = git("rev-parse", "HEAD", cwd=src)
        mir = os.path.join(mirror, q.MIRROR_REPO)
        os.makedirs(mirror)
        git("init", "-q", "--bare", mir)
        git("fetch", "-q", src, "+main:refs/mirror/heads/main", "+%s:refs/mirror/pull/9" % head, cwd=mir)
        seen = {}

        def real(argv, timeout, env=None):
            if argv[0] == "dume":
                return 0, ""
            if argv[0] == "bash":
                work = argv[argv.index("--repo") + 1]
                seen["mb"] = git("merge-base", main, head, cwd=work)
                seen["base"] = argv[argv.index("--base") + 1]
                return 0, ""
            return q.real_run(argv, timeout, env)
        out = []
        q.tick(Args(runs, mirror, True, {"1": BODY}), {"1": row(9, head)}, out.append, real)
        self.assertEqual(seen.get("base"), main, out)
        self.assertEqual(seen.get("mb"), fork, "the clone holds the commit the head branched from: qa_run can take its merge-base")


if __name__ == "__main__":
    unittest.main()
