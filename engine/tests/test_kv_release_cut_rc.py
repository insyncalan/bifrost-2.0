"""Fixes clark-plan #2114: release_tick --kv --cut accepts vN.N.N and vN.N.N-rcN. The in-tag check runs against the rc tag; an rc tag is never a published release: no event, no stage move, no request, no publish, no filing, no state write."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import release_tick as rt  # noqa: E402
import ready_fix_tick  # noqa: E402  # row 2361: the apply path loads the dume client

SHA, SHA2, RC = "939b6575" + "a" * 32, "b" * 40, "v1.5.4-rc1"
CUT = {"tag": RC, "ubuntu": "pass", "macos": "pass", "published": False, "skipped": False, "actor": "bot", "when": "2026-12-06T11:00:00+04:00"}
REFUSED = "NOT CHECKED: the --cut file has no tag vN.N.N or vN.N.N-rcN and is not skipped"


def row(stage=5, sha=SHA):
    r = {"stage": stage, "stage_numbering": 2}
    if sha is not None:
        r["gh_state"] = {"merge_sha": sha}
    return r


class Git:
    """exit code per merge sha: {sha: code}, default 0."""
    def __init__(self, codes=None):
        self.codes, self.calls = codes or {}, []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        return type("R", (), {"returncode": self.codes.get(cmd[-2], 0)})()


class Stub:
    def __init__(self, rows):
        self._rows, self.closed, self.moves = rows, False, []

    def rows(self):
        return self._rows

    def failed_lines(self):
        return []

    def move(self, *a, **k):
        self.moves.append((a, k))
        raise AssertionError("a stage move was written")

    def close(self):
        self.closed = True


class RcCut(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def cut_file(self, **kw):
        p = os.path.join(self.d.name, "cut.json")
        with open(p, "w") as f:
            json.dump({**CUT, **kw}, f)
        return p

    def run_main(self, args, git, stub):
        out, err = [], io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: stub), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *x, **y: {"status": "done"})):  # row 2361: stage_sender + dume stub
            rc = rt.main(args, out=out.append, git=git)
        return rc, out, err.getvalue()

    def assert_no_release(self, out):
        for x in out:
            for bad in ("WOULD event", "WOULD request", "WOULD publish", "WOULD filing", "DONE event", "DONE publish", "SENT request"):
                self.assertFalse(x.startswith(bad), x)
        self.assertIn("events=0", out[-1])
        self.assertIn("publish=none", out[-1])
        self.assertIn("writes=0", out[-1])

    def test_read_cut_accepts_plain_and_rc_tags(self):
        for tag in ("v1.5.4", "v1.5.4-rc1", "v10.0.123-rc12"):
            c, why = rt.read_cut(self.cut_file(tag=tag))
            self.assertEqual((c["tag"], why), (tag, None))

    def test_read_cut_refuses_other_tags_with_a_not_checked_line(self):
        for tag in ("v1.5.4-x", "1.5.4-rc1", "v1.5.4-rc", "v1.5.4-rc1-x", "v1.5.4-RC1", "v1.5-rc1", "v1.5.4-rc１", "v1.5.4-rc1\n", "v1.5.4-rc1 "):
            c, why = rt.read_cut(self.cut_file(tag=tag))
            self.assertIsNone(c, tag)
            self.assertEqual(why, REFUSED, tag)

    def test_rc_cut_gives_an_in_tag_result_per_ticket_and_no_release(self):
        git = Git({SHA2: 1})
        stub = Stub({"1": row(5), "2": row(5, sha=SHA2), "3": row(5, sha=None)})
        rc, out, err = self.run_main(["--kv", "--cut", self.cut_file()], git, stub)
        self.assertEqual(sorted({c[-1] for c in git.calls}), [RC + "^{commit}"])      # the check ran against the rc tag
        self.assertIn("rc in tag: 1 released in %s" % RC, out)
        self.assertIn("rc in tag: 2 not in tag %s" % RC, out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 3: no merge sha") for x in out), out)
        self.assert_no_release(out)
        self.assertEqual(rc, 2)
        self.assertEqual(stub.moves, [])

    def test_rc_cut_all_in_tag_is_exit_0_and_still_no_release(self):
        rc, out, err = self.run_main(["--kv", "--cut", self.cut_file()], Git(), Stub({"1": row(5)}))
        self.assertEqual(rc, 0, out)
        self.assertIn("rc in tag: 1 released in %s" % RC, out)
        self.assert_no_release(out)

    def test_rc_cut_not_checked_reason_when_git_cannot_answer(self):
        rc, out, err = self.run_main(["--kv", "--cut", self.cut_file()], Git({SHA: 128}), Stub({"1": row(5)}))
        self.assertEqual(rc, 1, out)
        self.assertTrue(any(x.startswith("rc in tag: 1 not checked") and "git exit 128" in x for x in out), out)
        self.assert_no_release(out)

    def test_rc_cut_with_published_true_and_apply_writes_nothing(self):
        stub = Stub({"1": row(5)})
        state, send = os.path.join(self.d.name, "s.json"), os.path.join(self.d.name, "send.jsonl")
        rc, out, err = self.run_main(["--kv", "--cut", self.cut_file(published=True), "--state", state, "--send", send, "--apply"], Git(), stub)
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(stub.moves, [])
        self.assertFalse(os.path.exists(state), "no state written for an rc tag")
        self.assertFalse(os.path.exists(send), "no send file line for an rc tag")
        self.assert_no_release(out)

    def test_plain_tag_still_releases(self):
        git = Git()
        rc, out, err = self.run_main(["--kv", "--cut", self.cut_file(tag="v1.5.4")], git, Stub({"1": row(5)}))
        self.assertTrue(any(x.startswith("WOULD event") for x in out), out)
        self.assertTrue(any(x.startswith("WOULD publish") for x in out), out)
        self.assertEqual(git.calls[0][-1], "v1.5.4^{commit}")

    def test_an_rc_tag_is_not_a_published_release(self):
        ev, fact, why = rt.kv_published({"tag": RC, "actor": "bot", "when": "w"})
        self.assertEqual((ev, fact), ([], None))
        self.assertTrue(why.startswith("NOT CHECKED: ") and "rc" in why, why)
        ev, fact, why = rt.kv_published({"tag": "v1.5.4", "actor": "bot", "when": "w"})
        self.assertEqual(len(ev), 1)
        self.assertIsNone(why)


if __name__ == "__main__":
    unittest.main()
