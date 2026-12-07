"""Row 2144: tools/sweep_comments.py makes STATE/issue-comments.json ({ticket: [comment bodies, oldest first]}), the file tools/sweep_tick.py --comments reads for the done-check rung.
Everything is injected: a stub KV opener, a fake Dum-E document reader, a temp folder. No live KV, no Dum-E, no GitHub, no crontab. No test is skipped."""
import importlib
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_ledger  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "sweep_comments.py")
MAX_BYTES = 8 * 1024 * 1024


def contract_verdict(ticket, comments):
    """The documented rule of row 2134's donecheck_data: the NEWEST line starting APPROVE- or NOT-COMPLETE-DONECHECK that carries the ticket id as its own number wins; no key = None (NOT CHECKED)."""
    if ticket not in comments["comments"]:
        return None
    pat = re.compile(r"^\s*(APPROVE|NOT-COMPLETE)-DONECHECK\b.*(?<![\w#-])" + re.escape(ticket) + r"(?!\w)")
    verdict = None
    for body in (c["body"] for c in comments["comments"][ticket]):
        for ln in body.splitlines():
            m = pat.match(ln)
            if m:
                verdict = "pass" if m.group(1) == "APPROVE" else "fail"
    return verdict


def tool():
    return importlib.import_module("sweep_comments")


class KV:
    """A stand-in for the opened KVLedger (read only)."""
    def __init__(self, rows, boom=None):
        self.r, self.boom, self.closed = rows, boom, 0

    def rows(self):
        if self.boom is not None:
            raise self.boom
        return self.r

    def failed_lines(self):
        return []

    def close(self):
        self.closed += 1


def row(stage):
    return {"stage": stage, "stage_numbering": 2, "sub_state": None, "pr": 5}


class Dume:
    """The fake Dum-E document reader: doc(ticket) -> the stored issue document or None; it records every call."""
    def __init__(self, docs, boom=()):
        self.docs, self.boom, self.calls = docs, set(boom), []

    def __call__(self, t):
        self.calls.append(t)
        if t in self.boom:
            raise OSError("store down")
        return self.docs.get(t)


def doc(*bodies):
    return {"body": "ticket text", "comments": [{"body": b, "id": i, "user": "insyncalan", "created_at": "2026-12-06T10:%02d:00Z" % i} for i, b in enumerate(bodies)]}


def run(rows, reader, out_path, *extra, boom=None):
    lines = []
    rc = tool().main(["--out", out_path] + list(extra), out=lines.append, opener=lambda n: KV(rows, boom), reader=reader)
    return rc, lines


def texts(p):
    """The bodies per ticket of a written format-2 file."""
    return {t: [c["body"] for c in v] for t, v in json.loads(slurp(p))["comments"].items()}


def slurp(p):
    with open(p) as f:
        return f.read()


class Defect2144(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "issue-comments.json")

    def test_tool_writes_the_comments_per_ticket(self):
        """AP1"""
        rd = Dume({"11": doc("first", "APPROVE-DONECHECK 11 abc"), "12": doc()})
        rc, lines = run({"11": row(5), "12": row(2)}, rd, self.out, "--write")
        self.assertEqual(rc, 0, lines)
        self.assertEqual(texts(self.out), {"11": ["first", "APPROVE-DONECHECK 11 abc"], "12": []})
        self.assertTrue(stat.S_ISREG(os.lstat(self.out).st_mode))
        self.assertEqual(stat.S_IMODE(os.lstat(self.out).st_mode), 0o600)
        self.assertIn("sweep_comments tickets=2 entries=2 not_checked=0 written=%s" % self.out, lines[-1])

    def test_comments_are_sorted_oldest_first(self):
        """Head ruling: the stored order is not trusted; stable for equal times; no created_at is NOT CHECKED"""
        cs = [{"body": "c", "created_at": "2026-12-06T12:00:00Z"}, {"body": "a", "created_at": "2026-12-06T10:00:00Z"},
              {"body": "b1", "created_at": "2026-12-06T14:00:00+04:00"}, {"body": "b2", "created_at": "2026-12-06T10:00:00Z"}]
        bad = {"comments": [{"body": "x", "created_at": "2026-12-06T10:00:00Z"}, {"body": "y"}]}
        rd = Dume({"11": {"comments": cs}, "12": bad})
        rc, lines = run({"11": row(5), "12": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 2)
        self.assertEqual(texts(self.out), {"11": ["a", "b1", "b2", "c"]})      # a, b1 (14:00+04:00) and b2 are all 10:00Z: stored order kept
        self.assertEqual(len([x for x in lines if "ticket 12:" in x]), 1)

    def test_unreadable_ticket_is_absent_and_not_checked(self):
        """AP2"""
        rd = Dume({"11": doc("a"), "13": doc("b", 7)}, boom=["12"])      # 12 raises, 13 has a comment that is no text, 14 has no stored copy
        rc, lines = run({"11": row(5), "12": row(5), "13": row(5), "14": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 2)
        self.assertEqual(texts(self.out), {"11": ["a"]})
        nc = [x for x in lines if x.startswith("NOT CHECKED: ticket")]
        self.assertEqual(len(nc), 3, lines)
        for t in ("12", "13", "14"):
            self.assertEqual(len([x for x in nc if "ticket %s:" % t in x]), 1, lines)
        self.assertIn("not_checked=3", lines[-1])

    def test_tool_reads_only_through_dume(self):
        """AP3"""
        rd = Dume({"11": doc("a")})
        boom = AssertionError("no process may be started")
        with mock.patch("subprocess.run", side_effect=boom), mock.patch("subprocess.Popen", side_effect=boom), mock.patch("os.system", side_effect=boom):
            rc, lines = run({"11": row(5)}, rd, self.out, "--write")
        self.assertEqual((rc, rd.calls), (0, ["11"]))
        src = slurp(TOOL)
        for word in ("subprocess", "os.system", "urllib", "requests", "http.client", "socket"):
            self.assertNotIn(word, src)
        self.assertNotIn('"gh"', src)
        self.assertNotIn("'gh'", src)
        self.assertIsNone(re.search(r"\bgh\b", src))      # no gh command and no mention of one

    def test_a_failed_run_leaves_the_old_file(self):
        """AP4"""
        old = '{"99": ["old"]}\n'
        with open(self.out, "w") as f:
            f.write(old)
        # the KV cannot be read, the opener raises, nothing could be read from Dum-E, a bad write: the old file stays byte for byte
        cases = [
            dict(rows={"11": row(5)}, rd=Dume({"11": doc("a")}), boom=OSError("kv down")),
            dict(rows={"11": row(5)}, rd=Dume({}, boom=["11"])),
            dict(rows={"11": row(5)}, rd=Dume({})),
        ]
        for c in cases:
            rc, lines = run(c["rows"], c["rd"], self.out, "--write", boom=c.get("boom"))
            self.assertEqual(rc, 2, lines)
            self.assertEqual(slurp(self.out), old, lines)
        lines = []
        rc = tool().main(["--out", self.out, "--write"], out=lines.append, opener=lambda n: (_ for _ in ()).throw(RuntimeError("no kv")), reader=Dume({}))
        self.assertEqual((rc, slurp(self.out)), (2, old))
        with mock.patch("os.replace", side_effect=OSError("disk")):
            rc, lines = run({"11": row(5)}, Dume({"11": doc("a")}), self.out, "--write")
        self.assertEqual((rc, slurp(self.out)), (2, old))
        self.assertEqual([n for n in os.listdir(self.tmp.name)], ["issue-comments.json"])      # no temp file is left
        rc, lines = run({"11": row(5)}, Dume({"11": doc("a")}), self.out)      # dry: nothing written
        self.assertEqual(slurp(self.out), old)
        self.assertIn("written=-", lines[-1])

    def test_sweep_reads_the_written_file_for_a_stage_5_row(self):
        """AP5: the file the tool writes is what the sweep's done-check reader takes for a stage 5 row (the reader is row 2134's donecheck_data)."""
        rd = Dume({"21": doc("note", "APPROVE-DONECHECK 21 deadbeef by Romanoff"), "22": doc("NOT-COMPLETE-DONECHECK 22 deadbeef by Romanoff"), "23": doc("APPROVE-DONECHECK 230 deadbeef by Romanoff")})
        rc, lines = run({"21": row(5), "22": row(5), "23": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 0, lines)
        st = os.lstat(self.out)
        self.assertTrue(stat.S_ISREG(st.st_mode) and st.st_size <= MAX_BYTES)
        got = json.loads(slurp(self.out))
        self.assertIsInstance(got, dict)
        for t, bodies in got["comments"].items():
            self.assertIsInstance(t, str)
            self.assertIsInstance(bodies, list)
            self.assertTrue(all(isinstance(b["body"], str) for b in bodies))
        self.assertEqual(len(got["comments"]["21"]), 2)      # the two stored bodies, oldest first (the earlier assert, kept)
        self.assertIn("APPROVE-DONECHECK 21", got["comments"]["21"][1]["body"])      # the done-check line is in the second body (the earlier assert, kept)
        from bifrost.sweep_readers import donecheck_data      # row 2134 is on main
        for t, verdict in (("21", "pass"), ("22", "fail")):
            self.assertEqual(contract_verdict(t, got), verdict)
            self.assertEqual(donecheck_data(t, got), {"verdict": verdict})
        self.assertEqual(contract_verdict("23", got), None)
        self.assertEqual(donecheck_data("23", got), {"verdict": None})
        self.assertIsNone(contract_verdict("99", got))      # no key = NOT CHECKED
        self.assertIsNone(donecheck_data("99", got))

    def test_out_that_is_a_symlink_or_fifo_is_refused(self):
        """Symlink and FIFO --out are REFUSED rc 2, dry and --write, and nothing behind them is touched"""
        target = os.path.join(self.tmp.name, "target.txt")
        with open(target, "w") as f:
            f.write("keep")
        link = os.path.join(self.tmp.name, "link.json")
        os.symlink(target, link)
        fifo = os.path.join(self.tmp.name, "fifo.json")
        os.mkfifo(fifo)
        for p in (link, fifo):
            for extra in ((), ("--write",)):
                rd = Dume({"11": doc("a")})
                rc, lines = run({"11": row(5)}, rd, p, *extra)
                self.assertEqual(rc, 2, lines)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith("REFUSED: --out "), lines)
                self.assertEqual(rd.calls, [])      # refused before any read
        self.assertEqual(slurp(target), "keep")
        self.assertTrue(os.path.islink(link) and stat.S_ISFIFO(os.lstat(fifo).st_mode))
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["fifo.json", "link.json", "target.txt"])      # no temp file

    def test_file_over_8_mib_is_not_written(self):
        """The 8 MiB cap: over it nothing is written and the old file stays; just under it is written"""
        old = '{"99": ["old"]}\n'
        with open(self.out, "w") as f:
            f.write(old)
        # row 2160: each entry is capped on its own (1 MiB) first; ten entries of 1000 KiB are each under it but sum to over 9 MiB,
        # so the largest are omitted (ties by ticket number) until the file fits under 8 MiB
        mid = "x" * (1000 * 1024)
        tickets = [str(n) for n in range(11, 21)]
        rc, lines = run({t: row(5) for t in tickets}, Dume({t: doc(mid) for t in tickets}), self.out, "--write")
        self.assertEqual(rc, 2, lines[-3:])
        omitted = [x for x in lines if x.startswith("NOT CHECKED: ticket ") and "over the cap, omitted" in x]
        self.assertEqual(len(omitted), 2, lines)
        self.assertIn("ticket 11:", omitted[0])
        self.assertIn("ticket 12:", omitted[1])
        self.assertIn("written=" + self.out, lines[-1])
        self.assertEqual(sorted(texts(self.out)), sorted(tickets[2:]))
        self.assertLessEqual(os.lstat(self.out).st_size, MAX_BYTES)
        self.assertEqual(os.listdir(self.tmp.name), ["issue-comments.json"])
        small = "x" * (1023 * 1024)      # just under the per-ticket cap; eight of them are just under 8 MiB
        eight = [str(n) for n in range(11, 19)]
        rc, lines = run({t: row(5) for t in eight}, Dume({t: doc(small) for t in eight}), self.out, "--write")
        self.assertEqual(rc, 0, lines[-3:])
        self.assertLessEqual(os.lstat(self.out).st_size, MAX_BYTES)
        self.assertGreater(os.lstat(self.out).st_size, MAX_BYTES - 64 * 1024)
        self.assertEqual(texts(self.out), {t: [small] for t in eight})

    def test_cron_timeout_stays_300(self):
        """The cron kill time stays 300 s (healthy read 0.37 s per row measured); a kill leaves the old file"""
        lines = []
        self.assertEqual(tool().main(["--print-cron", "--state-dir", "/s"], out=lines.append), 0)
        self.assertTrue(lines[1].startswith("41 * * * * timeout -k 10 300 flock -n "), lines)
        self.assertEqual(tool().CRON_TIMEOUT, "timeout -k 10 300")

if __name__ == "__main__":
    unittest.main()
