"""Row 2047: tools/reconcile_daily.py, the daily 05:00 (Dubai) ledger-vs-GitHub reconcile. Read only. Fixtures only: a fake KV that fails on any call but the reads, a board dict, GitHub facts as a dict; nothing opens NATS, Dum-E or GitHub.
GitHub facts per ticket: {"issue": "open"|"closed", "pr": number|None, "pr_state": "open"|"merged"|"closed"|None, "owner": text|None}."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
import reconcile_daily as rd  # noqa: E402
import drift_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 4, 5, 0, tzinfo=DUBAI)
SRC = os.path.join(HERE, "..", "..", "tools", "reconcile_daily.py")


class FakeKV:
    """rows(), failed_lines() and close() only: any other attribute (a write, a set, a put, a delete) is a test failure."""

    def __init__(self, rows, failed=()):
        self._rows, self._failed, self.calls = rows, list(failed), []

    def rows(self):
        self.calls.append("rows")
        return self._rows

    def failed_lines(self):
        self.calls.append("failed_lines")
        return list(self._failed)

    def close(self):
        self.calls.append("close")

    def __getattr__(self, name):
        raise AssertionError("the reconcile used a KV method that is not a read: " + name)


def row(stage, **kw):
    return dict({"stage": stage, "stage_numbering": 2}, **kw)


def board(**kw):
    return {t: {"status": s, "release": None} for t, s in kw.items()}


def gh(issue="open", pr=None, pr_state=None, owner=None):
    return {"issue": issue, "pr": pr, "pr_state": pr_state, "owner": owner}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name

    def go(self, rows, brd, facts, *argv, failed=(), kv=None, board_ok=True):
        self.kv = kv or FakeKV(rows, failed)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = rd.main(["--kv"] + list(argv), kv_open=lambda by: self.kv, read_board=lambda now: brd if board_ok else None, read_github=lambda tickets: facts, clock=lambda: NOW)
        self.out = out.getvalue().splitlines()
        return rc

    def files(self):
        return sorted(os.listdir(self.d))


class ReadOnly(Base):
    def test_never_writes_ledger_board_or_github(self):
        rows = {"10": row(5, pr=7), "11": row(1)}
        facts = {"10": gh("open", 7, "merged"), "11": gh("open")}
        for argv in ((), ("--write", "--report", os.path.join(self.d, "r.json"))):
            self.go(rows, board(**{"10": "5 Merged", "11": "1 Ready for Build"}), facts, *argv)
            self.assertTrue(set(self.kv.calls) <= {"rows", "failed_lines", "close"}, self.kv.calls)
        with open(SRC, encoding="utf-8") as fh:
            code = fh.read()
        for bad in ("guard.write", "BOARD_SET", ".put(", ".update(", ".delete(", "--apply", "dume_cli", "subprocess"):
            self.assertNotIn(bad, code, bad)
        self.assertNotRegex(code, r"\bgh\s+(api|issue|pr|repo)\b")

    def test_dry_writes_nothing_and_write_makes_one_report_atomically(self):
        rep = os.path.join(self.d, "out", "reconcile.json")
        os.makedirs(os.path.dirname(rep))
        rows = {"10": row(5)}
        self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("open")}, "--report", rep)
        self.assertEqual(os.listdir(os.path.dirname(rep)), [])
        self.assertIn("mode=dry", self.out[-2] if self.out[-1].startswith("{") else self.out[-1])
        calls = []
        real = os.replace
        with mock.patch.object(rd.os, "replace", lambda a, b: (calls.append((os.path.dirname(a), b)), real(a, b))[1]):
            self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("open")}, "--write", "--report", rep)
        self.assertEqual(os.listdir(os.path.dirname(rep)), ["reconcile.json"])
        self.assertEqual(calls, [(os.path.dirname(rep), rep)])
        with open(rep) as fh:
            self.assertEqual(json.load(fh)["mismatches"][0]["row"], "10")
        self.assertEqual(self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("open")}, "--write"), 2)      # --write without --report is refused, nothing written
        self.assertEqual(os.listdir(os.path.dirname(rep)), ["reconcile.json"])


class Mismatches(Base):
    def test_an_empty_ledger_owner_is_no_owner_so_no_owner_mismatch(self):
        rows = {"10": row(2, owner=""), "11": row(2, owner="Cap")}
        facts = {"10": gh("open", None, None, "Stark"), "11": gh("open", None, None, "")}
        brd = board(**{"10": "2 Build", "11": "2 Build"})
        self.assertEqual(self.go(rows, brd, facts), 0)      # clark-plan #2115: '' on either side is not an owner drift
        self.assertFalse([l for l in self.out if "owner" in l and "MISMATCH" in l])

    def test_each_mismatch_lists_row_field_ledger_and_github_value(self):
        rows = {"10": row(5, pr=7, owner="Cap"), "11": row(2, pr=8, owner="Cap"), "12": row(1, owner="Cap")}
        facts = {"10": gh("open", 7, "merged", "Cap"), "11": gh("open", 9, "open", "Cap"), "12": gh("open", None, None, "Stark")}
        brd = board(**{"10": "5 Merged", "11": "2 Build", "12": "1 Ready for Build"})
        rep = os.path.join(self.d, "r.json")
        self.assertEqual(self.go(rows, brd, facts, "--write", "--report", rep), 1)
        with open(rep) as fh:
            got = json.load(fh)["mismatches"]
        self.assertEqual([(m["row"], m["field"], m["ledger"], m["github"]) for m in got],
                         [("10", "stage", "5 Merged", "issue open"), ("11", "pr", "8", "9"), ("12", "owner", "Cap", "Stark")])
        for m in got:
            self.assertEqual(sorted(m), ["field", "github", "ledger", "row"])
        self.assertIn("MISMATCH row 11 pr: ledger 8 github 9", self.out)

    def test_board_compare_reuses_drift_kv_drift(self):
        rows = {"10": row(1)}
        seen = []
        real = drift_daily.kv_drift

        def spy(r, b, day, closed=None, old_merged=None):
            seen.append((r, b, day))
            return real(r, b, day, closed, old_merged)
        with mock.patch.object(rd.drift_daily, "kv_drift", spy):
            self.go(rows, board(**{"10": "2 Build"}), {"10": gh("open")})
        self.assertEqual(seen, [(rows, board(**{"10": "2 Build"}), "2026-12-04")])
        self.assertIn("MISMATCH row 10 board_status: ledger 1 Ready for Build github 2 Build", self.out)


class Exit(Base):
    def test_clean_run_exits_zero_only_when_nothing_not_checked(self):
        rows = {"10": row(1, pr=7, owner="Cap")}
        brd = board(**{"10": "1 Ready for Build"})
        self.assertEqual(self.go(rows, brd, {"10": gh("open", 7, "open", "Cap")}), 0)
        self.assertIn("mismatches=0", self.out[-1])
        self.assertIn("not_checked=0", self.out[-1])
        self.assertFalse(any(ln.startswith("{") for ln in self.out))
        self.assertEqual(self.go(rows, brd, {}), 2)      # no GitHub facts for the open row
        self.assertIn("not_checked=1", self.out[-2] if self.out[-1].startswith("{") else self.out[-1])

    def test_failed_read_is_not_checked_never_no_mismatch(self):
        rows = {"10": row(1)}
        brd = board(**{"10": "1 Ready for Build"})
        rc = self.go(rows, brd, {"10": gh("open")}, failed=["NOT CHECKED: ticket 11: the KV read failed"])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 11: the KV read failed", self.out)
        self.assertEqual(self.go(rows, None, {"10": gh("open")}, board_ok=False), 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: ") and "board" in ln for ln in self.out), self.out)
        self.assertEqual(self.go(rows, brd, None), 2)      # the GitHub read failed as a whole
        self.assertTrue(any(ln.startswith("NOT CHECKED: ") and "GitHub" in ln for ln in self.out), self.out)
        for ln in self.out:
            self.assertNotIn("mismatches=0 not_checked=0", ln)
            self.assertNotIn("Traceback", ln)

    def test_mismatch_prints_one_json_alert_line(self):
        rows = {"10": row(5)}
        rep = os.path.join(self.d, "r.json")
        rc = self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("open")}, "--write", "--report", rep)
        self.assertEqual(rc, 1)
        alerts = [ln for ln in self.out if ln.startswith("{")]
        self.assertEqual(len(alerts), 1)
        a = json.loads(alerts[0])
        self.assertEqual(sorted(a), ["exit", "job", "mismatches", "not_checked", "report"])
        self.assertEqual((a["job"], a["exit"], a["mismatches"], a["not_checked"], a["report"]), ("reconcile_daily", 1, 1, 0, rep))
        self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("open")})
        self.assertIsNone(json.loads([ln for ln in self.out if ln.startswith("{")][0])["report"])


class Cron(Base):
    def test_print_cron_is_0100_utc_and_installs_nothing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = rd.main(["--print-cron", "--state-dir", "/s", "--repo-dir", "/c", "--python", "/p/py"])
        lines = out.getvalue().splitlines()
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "# once, by hand, before installing the line below: mkdir -p /s/logs")
        self.assertEqual(lines[1], "0 1 * * * flock -n /s/reconcile-daily.cron.lock /p/py /c/tools/reconcile_daily.py --kv --write --report /s/reconcile-daily.json >> /s/logs/reconcile-daily.out 2>&1")
        self.assertEqual(os.listdir(self.d), [])


class Hostile(Base):
    """Reader findings on this PR: every one is one NOT CHECKED line (or an escaped value), exit 2 or 1, never a traceback and never a clean pass."""

    def no_traceback(self):
        for ln in self.out:
            self.assertNotIn("Traceback", ln)

    def test_bad_github_facts_are_not_checked(self):
        rows, brd = {"10": row(5)}, board(**{"10": "5 Merged"})
        bad = [{"issue": "bogus"}, {}, {"issue": "open", "pr_state": "weird"}, {"issue": "open", "pr": "7"}, {"issue": "open", "pr": float("nan")},
               {"issue": "open", "pr": True}, {"issue": "open", "owner": ["a"]}, {"issue": "open", "pr": 10 ** 400}, "text", 5]
        for f in bad:
            self.assertEqual(self.go(rows, brd, {"10": f}), 2, f)
            self.assertTrue(any(ln.startswith("NOT CHECKED: ticket 10") for ln in self.out), (f, self.out))
            self.assertNotIn("mismatches=0 not_checked=0", self.out[-2])
            self.no_traceback()

    def test_nan_in_facts_file_is_not_checked(self):
        f = os.path.join(self.d, "f.json")
        for body in ('{"10": {"issue": "open", "pr": NaN}}', '{"10": {"issue": "open", "pr": Infinity}}'):
            with open(f, "w") as fh:
                fh.write(body)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = rd.main(["--kv", "--github-json", f], kv_open=lambda by: FakeKV({"10": row(1)}), read_board=lambda now: board(**{"10": "1 Ready for Build"}), clock=lambda: NOW)
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: the GitHub read failed", out.getvalue())

    def test_fifo_and_directory_facts_files_are_not_opened(self):
        fifo = os.path.join(self.d, "fifo")
        os.mkfifo(fifo)
        for path in (fifo, self.d):
            for flag in ("--github-json", "--board-json"):
                out = io.StringIO()
                kw = {"read_board": lambda now: board(**{"10": "1 Ready for Build"})} if flag == "--github-json" else {"read_github": lambda t: {"10": gh("open")}}
                with contextlib.redirect_stdout(out):
                    rc = rd.main(["--kv", flag, path], kv_open=lambda by: FakeKV({"10": row(1)}), clock=lambda: NOW, **kw)
                self.assertEqual(rc, 2, (flag, path))
                self.assertIn("NOT CHECKED:", out.getvalue())
                self.assertNotIn("Traceback", out.getvalue())

    def test_bad_utf8_and_nested_json_are_not_checked(self):
        f = os.path.join(self.d, "f.json")
        for data in (b'{"10": "\xff\xfe"}', b"[" * 5000, b'{"10": {"issue": {"a": [[[]]]}}}'):
            with open(f, "wb") as fh:
                fh.write(data)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = rd.main(["--kv", "--github-json", f], kv_open=lambda by: FakeKV({"10": row(1)}), read_board=lambda now: board(**{"10": "1 Ready for Build"}), clock=lambda: NOW)
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED:", out.getvalue())
            self.assertNotIn("Traceback", out.getvalue())

    def test_raising_kv_is_one_not_checked_line(self):
        class Boom(FakeKV):
            def __init__(self, exc, which="rows"):
                FakeKV.__init__(self, {})
                self.exc, self.which = exc, which

            def rows(self):
                if self.which == "rows":
                    raise self.exc
                return {}

            def failed_lines(self):
                raise self.exc
        for kv in (Boom(RuntimeError("x")), Boom(ValueError("y")), Boom(IndexError("z"), "failed"), FakeKV([["a"]])):
            self.assertEqual(self.go({}, {}, {}, kv=kv), 2)
            self.assertEqual([ln for ln in self.out if ln.startswith("NOT CHECKED")].__len__(), 1, self.out)
            self.no_traceback()

    def test_newline_in_a_value_cannot_forge_a_line(self):
        rows = {"10": row(5, owner="a\nMISMATCH row 99 stage: x")}
        rc = self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("closed", None, None, "b\nNOT CHECKED: fake")})
        self.assertEqual(rc, 1)
        self.assertEqual([ln for ln in self.out if ln.startswith("MISMATCH row 99")], [])
        self.assertEqual([ln for ln in self.out if ln.startswith("NOT CHECKED: fake")], [])
        self.assertTrue(any("\\x0a" in ln for ln in self.out), self.out)

    def test_long_numbers_are_capped(self):
        rows = {"10": row(5, pr="9" * 400)}
        self.go(rows, board(**{"10": "5 Merged"}), {"10": gh("closed", 7)})
        for ln in self.out:
            self.assertLess(len(ln), 200, ln[:80])
        self.assertTrue(any("(400 chars)" in ln for ln in self.out), self.out)

    def test_day_must_be_ascii_date(self):
        for day in ("zzz", "2026-13-01", "2026-12-4", "\u0662\u0660\u0662\u0666-12-04", "2026-12-04\n"):
            self.assertEqual(self.go({"10": row(1)}, board(**{"10": "1 Ready for Build"}), {"10": gh("open")}, "--day", day), 2, day)
            self.assertEqual(self.out, ["REFUSED: --day must be ASCII YYYY-MM-DD"])
        self.assertEqual(self.go({"10": row(1)}, board(**{"10": "1 Ready for Build"}), {"10": gh("open")}, "--day", "2026-12-04"), 0)


if __name__ == "__main__":
    unittest.main()
