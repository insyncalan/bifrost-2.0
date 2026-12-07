"""Row 2228 (plan row N10): tools/daily_digest.py, the READ-ONLY daily escalation and improvement digest FILE (the retro stays Wanda's).
Plan acceptance: the file exists by 04:00 listing the day's escalations and stuck rows.

AP LIST (what must be true / exact value / test name). Tests are temp dirs and fakes only: no live KV, no real ~/wo/state, no network, no clock.
AP1  --stuck-hours default is 24; it must be ASCII digits 1..8760 (not 0, negative, NaN, inf, float, empty, other script), else usage error rc 2 and nothing written. test_ap1_stuck_hours_default_and_bounds
AP2  --out is refused (rc 2, one REFUSED line, nothing written, nothing hung) when: missing, no Dubai day YYYY-MM-DD in the file name, a name not ending .md or .txt, parent folder missing,
     an existing folder, a symlink (even to a regular file: the target stays unchanged), a FIFO, a NUL in the path. The token {day} in --out is replaced by the Dubai day. test_ap2_out_refusals, test_ap2_day_token
AP3  The file is written atomically: tmp file in the same folder then os.replace; no tmp file is left on success or on a failed write; an existing regular file is replaced whole. test_ap3_atomic_replace, test_ap3_no_tmp_left_on_failed_write
AP4  Exact headings, in this order: '# Daily digest YYYY-MM-DD (Dubai)', '## Escalations of the day', '## Stuck rows', '## NOT CHECKED'. test_ap4_headings
AP5  The Dubai day is computed with a fixed +04:00: now 2026-12-07 19:59:59 UTC = day 2026-12-07 23:59:59 Dubai; 20:00:00 UTC = 2026-12-08. --day YYYY-MM-DD (a real date, ASCII) overrides it, else rc 2. test_ap5_dubai_day, test_ap5_bad_day
AP6  Escalations: a JSON object line {kind: escalation, job, since, ts} in a regular file of --logs-dir with ts in [day 00:00, next day 00:00) Dubai is listed with job, since and ts; one outside the day is not; plain text lines are skipped. 'none' is printed with 'checked N files' when none. test_ap6_escalations_of_the_day
AP7  An escalation line with a job that is not text or a ts that is a bool, NaN, text, negative, over 10**15 or missing is NOT CHECKED (counted, never listed), rc 2. test_ap7_bad_escalation_lines
AP8  --logs-dir missing, not a folder or a symlink: NOT CHECKED with the reason. In it, a file that is not UTF-8, over 8 MiB, nested too deep for json, a symlink, a FIFO or a sub folder is NOT CHECKED by name and the other files are still read; an empty file is read (0 lines, no NOT CHECKED). rc 2 only when something is NOT CHECKED. test_ap8_logs_dir_traps, test_ap8_empty_file_is_fine
AP9  Stuck rows: a KV row at engine stage 1..4 (4R = sub_state rework, shown as 4R) with `entered` older than --stuck-hours is listed with ticket, stage name and age in whole hours; exactly the threshold is NOT stuck (older than only); fresher is not listed. Stage 0, 5, 6 are never stuck. test_ap9_stuck_rows
AP10 A stage 1..4 row whose `entered` is missing, a bool, a float, NaN, text, 0, negative, in the future, or over 10**15 is NOT CHECKED by ticket (never listed as stuck, never as fine); ts is NOT used in its place. rc 2. test_ap10_bad_entered
AP11 rows not a dict, a row that is not a dict, stage_numbering not 2, a stage outside 0..6 or a bad sub_state pair: NOT CHECKED, never a traceback; the keys the KV could not read (failed_lines) are in the NOT CHECKED section too. test_ap11_bad_rows
AP12 Without --kv: NOT CHECKED 'KV not asked' (no KV is opened). With --kv and a KV that cannot be opened (kv_open gives None, or raises): NOT CHECKED with the reason, rc 2, the file is still written. The KV is closed after the read. test_ap12_kv_not_asked_or_failed
AP13 No source is a silent empty list: --logs-dir not given = NOT CHECKED 'tick logs: --logs-dir not given'; --facts-dir not given = NOT CHECKED 'gh facts: --facts-dir not given'. A checked source with nothing in it says 'none (checked ...)'. test_ap13_no_silent_empty
AP14 It writes ONLY the --out file: the tree of every input folder is byte-identical after the run; the KV object only gets rows(), failed_lines() and close() (anything else raises); no socket is opened. test_ap14_writes_only_out
AP15 gh-facts folder: a file <ticket>-<head8>.json holding a JSON object is shown on that ticket's stuck line as 'facts <head8>'; a stuck ticket with none says 'no facts file'; a file that is not valid json, not an object, empty, has another name, is a symlink or a FIFO, or a missing folder is NOT CHECKED. test_ap15_facts_dir
AP16 One line per item: a ticket or job name with a newline or control character (a forged '## ' heading) is escaped; a list of more than 200 items shows 200 and 'and N more'. test_ap16_text_is_one_line_and_bounded
AP17 --print-cron prints three lines (mkdir comment, CRON_TZ=Asia/Dubai, the crontab line at 03:30 under flock and timeout) and writes and installs nothing; it needs --out with {day}, else REFUSED rc 2. test_ap17_print_cron
AP18 now must be a finite real number (not bool, text, NaN, inf, over 10**12): else REFUSED rc 2, nothing written. test_ap18_bad_now
AP19 rc 0 only when every source was checked and the file was written; anything NOT CHECKED = rc 2 (the file is still written, with the NOT CHECKED section). test_ap19_rc
AP20 A crash that is not a named case (kv_open or rows raising) is NOT CHECKED, rc 2, never a traceback. test_ap20_no_traceback
"""
import contextlib
import datetime
import hashlib
import importlib
import json
import math
import os
import socket
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = int(datetime.datetime(2026, 12, 7, 8, 0, 0, tzinfo=DUBAI).timestamp())
DAY0 = int(datetime.datetime(2026, 12, 7, 0, 0, 0, tzinfo=DUBAI).timestamp())
H = 3600


NOROWS = object()


def dd():
    return importlib.import_module("daily_digest")


def row(stage, entered, **kw):
    return dict({"stage": stage, "stage_numbering": 2, "entered": entered, "ts": NOW}, **kw)


class FakeKV:
    """rows(), failed_lines(), close() only: any other attribute (a write) raises AttributeError"""
    def __init__(self, rows, failed=()):
        self._rows, self._failed, self.closed = rows, list(failed), False

    def rows(self):
        if isinstance(self._rows, Exception):
            raise self._rows
        return self._rows

    def failed_lines(self):
        return list(self._failed)

    def close(self):
        self.closed = True


def put(path, data, mode="w"):
    with open(path, mode) as f:
        f.write(data)


def rd(path):
    with open(path, "rb") as f:
        return f.read()


def snap(path):
    out = {}
    for base, dirs, files in os.walk(path):
        for n in dirs + files:
            p = os.path.join(base, n)
            out[os.path.relpath(p, path)] = hashlib.sha256(rd(p)).hexdigest() if os.path.isfile(p) and not os.path.islink(p) else ("L" if os.path.islink(p) else "D")
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name
        self.outdir = os.path.join(self.t, "out")
        os.mkdir(self.outdir)
        self.out = os.path.join(self.outdir, "daily-digest-2026-12-07.md")

    def run_dd(self, argv, rows=NOROWS, kv=None, now=NOW, failed=()):
        lines = []
        kvl = kv if kv is not None else FakeKV({} if rows is NOROWS else rows, failed)
        opener = (lambda by: kvl) if kv is not False else (lambda by: None)
        rc = dd().main(argv, out=lines.append, now=now, kv_open=opener)
        self.kvl = kvl
        return rc, lines

    def text(self):
        with open(self.out, encoding="utf-8") as f:
            return f.read()

    def full(self, rows=NOROWS, extra=(), **kw):
        logs = os.path.join(self.t, "logs")
        facts = os.path.join(self.t, "facts")
        for d in (logs, facts):
            os.makedirs(d, exist_ok=True)
        return self.run_dd(["--out", self.out, "--kv", "--logs-dir", logs, "--facts-dir", facts, *extra], rows=rows, **kw)


class T(Base):
    def test_ap1_stuck_hours_default_and_bounds(self):
        rows = {"1": row(2, NOW - 24 * H - 1), "2": row(2, NOW - 24 * H)}
        rc, _ = self.full(rows)
        self.assertEqual(rc, 0)
        t = self.text()
        self.assertIn("ticket 1", t)
        self.assertNotIn("ticket 2 ", t)
        self.assertIn("older than 24 h", t)
        for bad in ("0", "-1", "nan", "inf", "1.5", "", "٣", "8761", "1e3", " 5", "5\n"):
            os.path.exists(self.out) and os.remove(self.out)
            rc, lines = self.run_dd(["--out", self.out, "--kv", "--stuck-hours", bad], rows=rows)
            self.assertEqual(rc, 2, bad)
            self.assertFalse(os.path.exists(self.out), bad)

    def test_ap2_out_refusals(self):
        victim = os.path.join(self.t, "victim.md")
        put(victim, "keep", "w")
        os.symlink(victim, os.path.join(self.outdir, "daily-digest-2026-12-07.md"))
        d = os.path.join(self.outdir, "daily-digest-2026-12-06.md")
        os.mkdir(d)
        fifo = os.path.join(self.outdir, "daily-digest-2026-12-05.md")
        os.mkfifo(fifo)
        cases = [None, os.path.join(self.outdir, "digest.md"), os.path.join(self.outdir, "daily-digest-2026-12-07.json"),
                 os.path.join(self.t, "nope", "daily-digest-2026-12-07.md"), d, os.path.join(self.outdir, "daily-digest-2026-12-07.md"), fifo,
                 self.outdir + "/daily-digest-2026-12-07\x00.md", ""]
        for c in cases:
            argv = ["--out", c] if c is not None else []
            rc, lines = self.run_dd(argv + ["--kv"], rows={})
            self.assertEqual(rc, 2, c)
            self.assertTrue(any(x.startswith("REFUSED") for x in lines) or c is None, (c, lines))
        self.assertEqual(rd(victim), b"keep")
        self.assertTrue(os.path.islink(os.path.join(self.outdir, "daily-digest-2026-12-07.md")))

    def test_ap2_day_token(self):
        rc, _ = self.run_dd(["--out", os.path.join(self.outdir, "d-{day}.txt"), "--kv"], rows={})
        self.assertTrue(os.path.isfile(os.path.join(self.outdir, "d-2026-12-07.txt")))

    def test_ap3_atomic_replace(self):
        put(self.out, "OLD" * 10000, "w")
        calls = []
        real = os.replace
        d = dd()
        d.os.replace = lambda a, b: (calls.append((a, b)), real(a, b))[1]
        try:
            self.run_dd(["--out", self.out, "--kv"], rows={})
        finally:
            d.os.replace = real
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], self.out)
        self.assertEqual(os.path.dirname(calls[0][0]), self.outdir)
        self.assertNotIn("OLD", self.text())
        self.assertEqual(os.listdir(self.outdir), [os.path.basename(self.out)])

    def test_ap3_no_tmp_left_on_failed_write(self):
        d = dd()
        real = os.replace
        def boom(a, b):
            raise OSError("disk")
        d.os.replace = boom
        try:
            rc, lines = self.run_dd(["--out", self.out, "--kv"], rows={})
        finally:
            d.os.replace = real
        self.assertEqual(rc, 2)
        self.assertEqual(os.listdir(self.outdir), [])
        self.assertTrue(any("NOT CHECKED" in x or "REFUSED" in x for x in lines))

    def test_ap4_headings(self):
        self.full({})
        heads = [x for x in self.text().splitlines() if x.startswith("#")]
        self.assertEqual(heads, ["# Daily digest 2026-12-07 (Dubai)", "## Escalations of the day", "## Stuck rows", "## NOT CHECKED"])

    def test_ap5_dubai_day(self):
        u = lambda h, m, s: int(datetime.datetime(2026, 12, 7, h, m, s, tzinfo=datetime.timezone.utc).timestamp())
        self.assertEqual(dd().dubai_day(u(19, 59, 59)), "2026-12-07")
        self.assertEqual(dd().dubai_day(u(20, 0, 0)), "2026-12-08")
        out = os.path.join(self.outdir, "x-{day}.md")
        self.run_dd(["--out", out, "--kv"], rows={}, now=u(20, 0, 0))
        self.assertTrue(os.path.isfile(os.path.join(self.outdir, "x-2026-12-08.md")))

    def test_ap5_bad_day(self):
        for bad in ("2026-13-01", "2026-02-30", "26-12-07", "2026-12-7", "٢٠٢٦-١٢-٠٧", "", "2026-12-07\n"):
            rc, _ = self.run_dd(["--out", self.out, "--kv", "--day", bad], rows={})
            self.assertEqual(rc, 2, bad)
            self.assertFalse(os.path.exists(self.out), bad)
        out = os.path.join(self.outdir, "y-{day}.md")
        self.run_dd(["--out", out, "--kv", "--day", "2026-12-01"], rows={})
        self.assertTrue(os.path.isfile(os.path.join(self.outdir, "y-2026-12-01.md")))

    def logs(self, name="tick.jsonl", lines=()):
        d = os.path.join(self.t, "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w") as f:
            f.write("\n".join(lines) + "\n")
        return d

    def test_ap6_escalations_of_the_day(self):
        esc = lambda job, since, ts: json.dumps({"kind": "escalation", "job": job, "since": since, "ts": ts})
        self.logs(lines=[esc("drift_daily", DAY0 - 5000, DAY0 + 10), esc("old_job", 1, DAY0 - 1), esc("next_job", 1, DAY0 + 86400),
                         esc("edge_last", 1, DAY0 + 86399), "2026-12-07 plain text escalation line", json.dumps({"kind": "beat", "job": "x", "ts": DAY0 + 5}), "[1,2]", "{bad json"])
        rc, _ = self.full({})
        t = self.text()
        self.assertIn("drift_daily", t)
        self.assertIn("edge_last", t)
        self.assertNotIn("old_job", t)
        self.assertNotIn("next_job", t)
        self.assertNotIn("plain text", t)
        self.assertEqual(rc, 0)
        os.remove(os.path.join(self.t, "logs", "tick.jsonl"))
        self.logs("empty.jsonl", ["{}"])
        self.full({})
        self.assertIn("none (checked 1 files)", self.text())

    def test_ap7_bad_escalation_lines(self):
        bad = [{"kind": "escalation", "job": "j", "since": 1, "ts": True}, {"kind": "escalation", "job": "j", "since": 1, "ts": "x"},
               {"kind": "escalation", "job": "j", "since": 1, "ts": -1}, {"kind": "escalation", "job": "j", "since": 1, "ts": 10 ** 16},
               {"kind": "escalation", "job": "j", "since": 1}, {"kind": "escalation", "job": ["a"], "since": 1, "ts": DAY0 + 1}]
        lines = [json.dumps(b) for b in bad] + ['{"kind": "escalation", "job": "nanjob", "since": 1, "ts": NaN}']
        self.logs(lines=lines)
        rc, _ = self.full({})
        t = self.text()
        self.assertEqual(rc, 2)
        self.assertNotIn("nanjob", t.split("## Stuck rows")[0].split("## Escalations of the day")[1])
        self.assertIn("none (checked 1 files)", t)
        self.assertIn("7 escalation lines", t.split("## NOT CHECKED")[1])

    def test_ap8_logs_dir_traps(self):
        d = self.logs("good.jsonl", [json.dumps({"kind": "escalation", "job": "goodjob", "since": 1, "ts": DAY0 + 5})])
        put(os.path.join(d, "binary.log"), b"\xff\xfe\x00bad", "wb")
        with open(os.path.join(d, "big.log"), "wb") as f:
            f.truncate(8 * 1024 * 1024 + 1)
        put(os.path.join(d, "deep.jsonl"), '{"kind": "escalation", "x": ' + "[" * 100000 + "]" * 100000 + "}\n", "w")
        os.symlink(os.path.join(d, "good.jsonl"), os.path.join(d, "link.jsonl"))
        os.mkfifo(os.path.join(d, "fifo.log"))
        os.mkdir(os.path.join(d, "sub"))
        rc, _ = self.full({})
        t = self.text()
        nc = t.split("## NOT CHECKED")[1]
        self.assertEqual(rc, 2)
        self.assertIn("goodjob", t)
        for n in ("binary.log", "big.log", "deep.jsonl", "link.jsonl", "fifo.log", "sub"):
            self.assertIn(n, nc)
        for bad in (os.path.join(self.t, "missing"), os.path.join(d, "good.jsonl"), os.path.join(self.t, "linkdir")):
            os.symlink(d, os.path.join(self.t, "linkdir")) if bad.endswith("linkdir") else None
            rc, _ = self.run_dd(["--out", self.out, "--kv", "--logs-dir", bad], rows={})
            self.assertEqual(rc, 2)
            self.assertIn("tick logs", self.text().split("## NOT CHECKED")[1])

    def test_ap8_empty_file_is_fine(self):
        d = os.path.join(self.t, "logs")
        os.makedirs(d)
        put(os.path.join(d, "e.log"), "")
        f = os.path.join(self.t, "facts")
        os.makedirs(f)
        rc, _ = self.run_dd(["--out", self.out, "--kv", "--logs-dir", d, "--facts-dir", f], rows={})
        self.assertEqual(rc, 0)
        self.assertIn("none (checked 1 files)", self.text())

    def test_ap9_stuck_rows(self):
        rows = {"10": row(1, NOW - 30 * H), "11": row(2, NOW - 49 * H - 5), "12": row(3, NOW - 100 * H), "13": row(4, NOW - 100 * H, sub_state="ready_to_merge"),
                "14": row(4, NOW - 100 * H, sub_state="rework"), "15": row(2, NOW - 24 * H), "16": row(2, NOW - 1 * H),
                "17": row(0, NOW - 999 * H), "18": row(5, NOW - 999 * H), "19": row(6, NOW - 999 * H, release="1.6")}
        self.full(rows)
        s = self.text().split("## Stuck rows")[1].split("## NOT CHECKED")[0]
        self.assertIn("ticket 10 Ready for Build 30 h", s)
        self.assertIn("ticket 11 Build 49 h", s)
        self.assertIn("ticket 12 QA 100 h", s)
        self.assertIn("ticket 13 Ready to Merge 100 h", s)
        self.assertIn("ticket 14 4R Rework 100 h", s)
        for t in ("15", "16", "17", "18", "19"):
            self.assertNotIn("ticket %s " % t, s)
        self.full(rows, extra=["--stuck-hours", "40"])
        s = self.text().split("## Stuck rows")[1]
        self.assertNotIn("ticket 10 ", s)
        self.assertIn("ticket 11 ", s)

    def test_ap10_bad_entered(self):
        bad = {"20": row(2, None), "21": row(2, True), "22": row(2, 1.5e9), "23": row(2, float("nan")), "24": row(2, "100"), "25": row(2, 0), "26": row(2, -5),
               "27": row(2, NOW + 100), "28": row(2, 10 ** 16), "29": {"stage": 2, "stage_numbering": 2, "ts": NOW - 999 * H}}
        rc, _ = self.full(bad)
        t = self.text()
        self.assertEqual(rc, 2)
        stuck = t.split("## Stuck rows")[1].split("## NOT CHECKED")[0]
        nc = t.split("## NOT CHECKED")[1]
        for k in bad:
            self.assertNotIn("ticket %s " % k, stuck)
            self.assertIn("ticket %s" % k, nc)
        self.assertIn("none (checked", stuck)

    def test_ap11_bad_rows(self):
        for rows in (None, [], "x", 5, {"1": None, "2": "x", "3": [], "4": {"stage": 2}, "5": {"stage": 2, "stage_numbering": 1, "entered": 1},
                                           "6": row(9, 1), "7": row(2, 1, sub_state="qa"), "8": row(True, 1), "9": {"stage": 2, "stage_numbering": 2, "entered": 1, "sub_state": ["x"]}}):
            rc, lines = self.full(rows, failed=["NOT CHECKED: read of ticket 77 failed: KeyError"])
            self.assertEqual(rc, 2, rows)
            nc = self.text().split("## NOT CHECKED")[1]
            self.assertIn("read of ticket 77 failed", nc)
            self.assertIn("KV rows", nc) if not isinstance(rows, dict) else self.assertIn("ticket 6", nc)

    def test_ap12_kv_not_asked_or_failed(self):
        opened = []
        lines = []
        rc = dd().main(["--out", self.out], out=lines.append, now=NOW, kv_open=lambda by: opened.append(by))
        self.assertEqual((rc, opened), (2, []))
        self.assertIn("KV not asked", self.text())
        rc, _ = self.run_dd(["--out", self.out, "--kv"], kv=False)
        self.assertEqual(rc, 2)
        self.assertIn("KV", self.text().split("## NOT CHECKED")[1])
        kv = FakeKV({})
        self.run_dd(["--out", self.out, "--kv"], kv=kv)
        self.assertTrue(kv.closed)

    def test_ap13_no_silent_empty(self):
        rc, _ = self.run_dd(["--out", self.out, "--kv"], rows={})
        nc = self.text().split("## NOT CHECKED")[1]
        self.assertEqual(rc, 2)
        self.assertIn("tick logs: --logs-dir not given", nc)
        self.assertIn("gh facts: --facts-dir not given", nc)
        self.assertIn("none (checked", self.text().split("## Stuck rows")[1].split("## NOT CHECKED")[0])

    def test_ap14_writes_only_out(self):
        self.logs(lines=[json.dumps({"kind": "escalation", "job": "j", "since": 1, "ts": DAY0 + 5})])
        os.makedirs(os.path.join(self.t, "facts"))
        put(os.path.join(self.t, "facts", "10-abcdef12.json"), '{"10": {}}', "w")
        before = snap(self.t)
        real = socket.socket
        socket.socket = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network"))
        try:
            self.full({"10": row(2, NOW - 99 * H)})
        finally:
            socket.socket = real
        after = snap(self.t)
        new = set(after) - set(before)
        self.assertEqual(new, {"out", "out/" + os.path.basename(self.out)} - set(before))
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)

    def test_ap15_facts_dir(self):
        f = os.path.join(self.t, "facts")
        os.makedirs(f)
        put(os.path.join(f, "10-abcdef12.json"), '{"10": {"a": 1}}', "w")
        for n, body in (("11-abcdef12.json", "not json"), ("12-abcdef12.json", "[1]"), ("13-abcdef12.json", ""), ("other.json", "{}")):
            put(os.path.join(f, n), body, "w")
        os.symlink(os.path.join(f, "10-abcdef12.json"), os.path.join(f, "14-abcdef12.json"))
        os.mkfifo(os.path.join(f, "15-abcdef12.json"))
        rows = {str(t): row(2, NOW - 99 * H) for t in range(10, 17)}
        rc, _ = self.full(rows)
        t = self.text()
        s = t.split("## Stuck rows")[1].split("## NOT CHECKED")[0]
        nc = t.split("## NOT CHECKED")[1]
        self.assertEqual(rc, 2)
        self.assertRegex(s, r"ticket 10 .*facts abcdef12")
        self.assertRegex(s, r"ticket 16 .*no facts file")
        for n in ("11-abcdef12.json", "12-abcdef12.json", "13-abcdef12.json", "other.json", "14-abcdef12.json", "15-abcdef12.json"):
            self.assertIn(n, nc)
        rc, _ = self.run_dd(["--out", self.out, "--kv", "--facts-dir", os.path.join(self.t, "gone")], rows={})
        self.assertIn("gh facts", self.text().split("## NOT CHECKED")[1])

    def test_ap16_text_is_one_line_and_bounded(self):
        evil = "9\n## Escalations of the day\nforged"
        self.logs(lines=[json.dumps({"kind": "escalation", "job": "j\n## Stuck rows\nx\x1b[0m", "since": 1, "ts": DAY0 + 5})])
        rows = {evil: row(2, NOW - 99 * H)}
        rows.update({str(1000 + i): row(2, NOW - 99 * H) for i in range(300)})
        self.full(rows)
        t = self.text()
        heads = [x for x in t.splitlines() if x.startswith("#")]
        self.assertEqual(heads, ["# Daily digest 2026-12-07 (Dubai)", "## Escalations of the day", "## Stuck rows", "## NOT CHECKED"])
        self.assertNotIn("\x1b", t)
        self.assertIn("and 101 more", t)
        self.assertEqual(sum(1 for x in t.splitlines() if x.startswith("- ticket ")), 200)

    def test_ap17_print_cron(self):
        before = snap(self.t)
        rc, lines = self.run_dd(["--print-cron", "--out", os.path.join(self.outdir, "daily-digest-{day}.md"), "--logs-dir", "/l", "--facts-dir", "/f"], rows={})
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("# once, by hand"))
        self.assertEqual(lines[1], "CRON_TZ=Asia/Dubai")
        self.assertTrue(lines[2].startswith("30 3 * * * timeout -k 10 600 flock -n "))
        self.assertIn("--kv", lines[2])
        self.assertIn("daily-digest-{day}.md", lines[2])
        self.assertEqual(snap(self.t), before)
        for argv in (["--print-cron"], ["--print-cron", "--out", self.out]):
            rc, lines = self.run_dd(argv, rows={})
            self.assertEqual(rc, 2)
            self.assertTrue(lines[0].startswith("REFUSED"))

    def test_ap18_bad_now(self):
        for bad in (True, "1", float("nan"), float("inf"), -float("inf"), 10 ** 13, None, [1]):
            rc, lines = self.run_dd(["--out", self.out, "--kv"], rows={}, now=bad)
            self.assertEqual(rc, 2, bad)
            self.assertFalse(os.path.exists(self.out), bad)
            self.assertTrue(lines[0].startswith("REFUSED"), bad)

    def test_ap19_rc(self):
        rc, _ = self.full({"1": row(2, NOW - 99 * H)})
        self.assertEqual(rc, 0)      # stuck rows listed is not NOT CHECKED
        self.assertTrue(os.path.isfile(self.out))
        rc, _ = self.full({"1": row(2, None)})
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.isfile(self.out))

    def test_ap20_no_traceback(self):
        for exc in (RuntimeError("boom"), KeyError("k"), RecursionError()):
            rc, lines = self.run_dd(["--out", self.out, "--kv"], kv=FakeKV(exc))
            self.assertEqual(rc, 2)
            self.assertIn("KV rows: the read failed", self.text().split("## NOT CHECKED")[1])
        def opener(by):
            raise RuntimeError("no nats")
        rc = dd().main(["--out", self.out, "--kv"], out=lambda x: None, now=NOW, kv_open=opener)
        self.assertEqual(rc, 2)
        self.assertIn("KV", self.text().split("## NOT CHECKED")[1])


if __name__ == "__main__":
    unittest.main()
