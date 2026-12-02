"""Row 1924 piece C (AP10): `recheck <N> --by <name>` gives one verdict for one ticket. Readers, KV and clock are fakes; nothing real runs."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from bifrost import ready  # noqa: E402

BODY = """# t
## Five items
Size: M
Split: none
Risk: none
Test cases:
1. a | test: t.py::A::a
2. b | test: t.py::A::b
3. c | test: t.py::A::c
4. d | test: t.py::A::d
5. e | test: t.py::A::e
"""
H = ready.five_items_hash(BODY)
ROW = {"stage": 1, "stage_numbering": 2, "ready_hash": H}


class FakeKV:
    def __init__(self, rows=None, failed=None):
        self.r, self.failed, self.writes, self.closed = rows if rows is not None else {"7": dict(ROW)}, failed or {}, [], False

    def rows(self):
        return self.r

    def failed_lines(self):
        return ["NOT CHECKED: key %s: %s" % kv for kv in self.failed.items()]

    def close(self):
        self.closed = True

    def write(self, *a, **k):
        self.writes.append(a)


class Recheck(unittest.TestCase):
    def go(self, argv, kv=None, files=None):
        import recheck
        d = tempfile.mkdtemp()
        paths = {}
        for k, v in (files or {}).items():
            paths[k] = os.path.join(d, k)
            with open(paths[k], "w") as fh:
                fh.write(v if isinstance(v, str) else json.dumps(v))
        argv = list(argv) + ["--controls", os.path.join(d, "c")]
        for k in paths:
            argv += ["--" + k, paths[k]]
        kv = kv or FakeKV()
        out = []
        rc = recheck.main(argv, kv_open=lambda by: kv, ts=lambda: "T", out=out.append)
        log = os.path.join(d, "c", "controls-log.jsonl")
        lines = open(log).read().splitlines() if os.path.exists(log) else []
        return rc, out, lines, kv

    def test_one_command_gives_a_verdict_for_one_ticket_and_never_passes_an_unread_check(self):
        good = {"bodies": {"7": BODY}, "stamps": {"7": H}}
        rc, out, log, kv = self.go(["7", "--by", "x"], files=good)
        self.assertEqual((rc, out[-1]), (0, "PASS"))
        self.assertEqual(len(out), 5)
        self.assertEqual(kv.writes, [])
        self.assertEqual(len(log), 1)
        e = json.loads(log[0])
        self.assertEqual((e["cmd"], e["target"], e["by"], e["after"]), ("recheck", "7", "x", "PASS"))
        for k in ("ts", "reason", "before"):
            self.assertIn(k, e)
        # a changed body: the hash no longer matches the row and the stamp
        rc, out, _, _ = self.go(["7", "--by", "x"], files={"bodies": {"7": BODY.replace("Size: M", "Size: S")}, "stamps": {"7": H}})
        self.assertEqual((rc, out[-1]), (1, "FAIL"))
        # a lint failure
        rc, out, _, _ = self.go(["7", "--by", "x"], files={"bodies": {"7": "no section"}, "stamps": {"7": H}})
        self.assertEqual((rc, out[-1]), (1, "FAIL"))
        # a stale stamp
        rc, out, _, _ = self.go(["7", "--by", "x"], files={"bodies": {"7": BODY}, "stamps": {"7": "0" * 64}})
        self.assertEqual((rc, out[-1]), (1, "FAIL"))
        # unread: no bodies file, no stamps file, no row, failed read, ticket not in files
        for argv, files, kv in (
            (["7", "--by", "x"], {"stamps": {"7": H}}, None),
            (["7", "--by", "x"], {"bodies": {"7": BODY}}, None),
            (["7", "--by", "x"], good, FakeKV(rows={})),
            (["7", "--by", "x"], good, FakeKV(rows={"7": dict(ROW)}, failed={"8": "OSError"})),
            (["7", "--by", "x"], {"bodies": {"8": BODY}, "stamps": {"7": H}}, None),
            (["7", "--by", "x"], {"bodies": "not json", "stamps": {"7": H}}, None),
            (["7", "--by", "x"], good, FakeKV(rows={"7": {"stage": 1, "stage_numbering": 2}})),
        ):
            rc, out, log, _ = self.go(argv, kv=kv, files=files)
            self.assertEqual((rc, out[-1]), (2, "NOT CHECKED"), (argv, files, out))
            self.assertEqual(json.loads(log[0])["after"], "NOT CHECKED")
        # engine stage 2 or later is never PASS (numbering 2: 3 = QA, 2 = Build, 6 = Released)
        for row in ({"stage": 3, "stage_numbering": 2, "ready_hash": H}, {"stage": 2, "stage_numbering": 2, "ready_hash": H}, {"stage": 6, "stage_numbering": 2, "ready_hash": H}):
            rc, out, _, _ = self.go(["7", "--by", "x"], kv=FakeKV(rows={"7": row}), files=good)
            self.assertNotEqual(out[-1], "PASS", row)
            self.assertEqual(rc, 2)
        # a name is required; nothing is read or logged
        rc, out, log, kv = self.go(["7", "--by", " "], files=good)
        self.assertEqual((rc, log), (2, []))
        self.assertTrue(out[0].startswith("REFUSED:"))

    def test_a_log_that_cannot_be_written_is_not_checked(self):
        import recheck
        d = tempfile.mkdtemp()
        blocker = os.path.join(d, "f")
        open(blocker, "w").close()
        out = []
        rc = recheck.main(["7", "--by", "x", "--controls", blocker], kv_open=lambda by: FakeKV(), ts=lambda: "T", out=out.append)
        self.assertEqual(rc, 2)
        self.assertTrue(out[-1].startswith("NOT CHECKED"))


if __name__ == "__main__":
    unittest.main()
