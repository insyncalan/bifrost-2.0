"""27-11: Dum-E git.commit.files also takes branch shard-times-<run id> with EXACTLY ONE file, dev/tools/shard_times.txt (P12 nightly hand-over).
Real validator and real consumer, fake transport only: no GitHub, no NATS, no network. The per-requester allow file is a temp {} (ALLOW_DEFAULT decides).
CI runs only engine/tests, so these live here and import the tower code by path. Run: cd engine && python3 -m unittest tests.test_dume_commit_files_shard_times_27_11"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tower"))
import dume_queue as Q  # noqa: E402
import dume_consumer as C  # noqa: E402

SHA = "e" * 40
TIMES = "dev/tools/shard_times.txt"
BR = "shard-times-45936741199"


class Gh:
    def __init__(self, ref_sha=None): self.calls, self.ref_sha = [], ref_sha

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and "/git/ref/" in path:
            if self.ref_sha: return 200, {"object": {"sha": self.ref_sha}}
            raise C.Fatal(404, "HTTP 404 Not Found")
        if method == "GET" and "/git/commits/" in path: return 200, {"sha": SHA, "tree": {"sha": "t" * 40}}
        if path.endswith("/git/blobs"): return 201, {"sha": "b" * 40}
        if path.endswith("/git/trees"): return 201, {"sha": "7" * 40}
        if path.endswith("/git/commits"): return 201, {"sha": "c" * 40}
        if path.endswith("/git/refs"): return 201, {"ref": body["ref"]}
        raise AssertionError((method, path))


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(self.d + "/st")
        open(self.d + "/st/dume-allow.json", "w").write("{}")
        p = mock.patch.object(Q, "ST", self.d + "/st"); p.start(); self.addCleanup(p.stop)
        self.msg = self.d + "/m.txt"; open(self.msg, "w").write("shard times refresh\n")
        self.src = self.d + "/shard_times.txt"; open(self.src, "w").write("tests/test_a.py 1.0\n")

    def pl(self, **kw):
        p = dict(base_sha=SHA, branch=BR, message_file=self.msg, files={TIMES: self.src}); p.update(kw); return p

    def rq(self, payload=None, who="jarvis", repo="code"):
        return Q.validate(Q.request("git.commit.files", repo, "", payload or self.pl(), who, "shard times", None))

    def bad(self, **kw):
        with self.assertRaises(Q.Invalid): self.rq(self.pl(**kw))

    def test_1_shard_times_payload_is_accepted_and_the_consumer_makes_one_commit_on_a_new_ref(self):
        f = Gh(); r = C.execute(self.rq(), False, f)
        self.assertEqual((r["status"], r["detail"]["branch"], r["detail"]["files"]), ("done", BR, [TIMES]), r)
        post = {p.split("/git/")[-1]: b for m, p, b in f.calls if m == "POST" and not p.endswith("blobs")}
        self.assertEqual((post["commits"]["parents"], post["refs"]), ([SHA], {"ref": "refs/heads/" + BR, "sha": "c" * 40}))
        self.assertEqual([c[0] for c in f.calls].count("POST"), 4)
        g = Gh(ref_sha="a" * 40); r = C.execute(self.rq(), False, g)       # an existing branch is never overwritten
        self.assertEqual(r["status"], "conflict"); self.assertFalse([c for c in g.calls if c[0] != "GET"])
        self.bad(update=True)                                              # no fast-forward of a shard-times branch either

    def test_2_a_second_file_is_refused(self):
        self.bad(files={TIMES: self.src, "README.md": self.src})
        self.bad(files={TIMES: self.src, "dev/tools/other.txt": self.src})

    def test_3_a_different_path_is_refused(self):
        for k in ("dev/tools/shard_times.txt.bak", "dev/tools/other.txt", "README.md", "../dev/tools/shard_times.txt", "/dev/tools/shard_times.txt", ".github/workflows/tests.yml"): self.bad(files={k: self.src})

    def test_4_a_release_path_on_a_shard_times_branch_is_refused(self):
        for k in ("src/clark/__init__.py", "README.md", "docs/zip/README.md", "dev/release-notes/1.3.10-plain.md", "dev/handchecks/1.3.10-sheet.md"): self.bad(files={k: self.src})

    def test_5_shard_times_file_on_a_release_branch_is_refused_and_release_branches_are_unchanged(self):
        self.bad(branch="release-v1.3.10")
        self.rq(self.pl(branch="release-v1.3.10", files={"src/clark/__init__.py": self.src, "dev/release-notes/1.3.10-plain.md": self.src}))
        self.rq(self.pl(branch="release-v1.3.10", files={"README.md": self.src}, update=True))

    def test_6_other_branch_names_are_refused(self):
        for b in ("shard-times-", "shard-times-12a", "shard-times-12\n", "main", "shard-times", "x/shard-times-12", "shard-times-12/x", "refs/heads/shard-times-12", ""): self.bad(branch=b)
        self.rq(self.pl(branch="shard-times-12"))

    def test_7_requesters_and_the_rest_are_unchanged(self):
        self.rq(who="jarvis"); self.rq(who="wanda")
        for who in ("parker", "romanoff", "friday", "tower"):
            with self.assertRaises(Q.Invalid): self.rq(who=who)
        with self.assertRaises(Q.Invalid): self.rq(repo="plan")
        for s in ("abc", "E" * 40, "e" * 39, None): self.bad(base_sha=s)
        self.bad(files={TIMES: "relative.txt"}); self.bad(message_file="rel.txt")


if __name__ == "__main__":
    unittest.main()
