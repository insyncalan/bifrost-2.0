"""P11 cutover steps: the "7 clean days" check (engine/tools/clean_days_check.py) over a drift log and the clock's own run lines. One test per done box of
docs/p11-cutover/steps-done.json that a script can check. Files are made here; nothing is read from a box."""
import datetime
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
H = 3600


def day_start(date):
    return int(datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp())


class CleanDays(unittest.TestCase):
    def setUp(self):
        import clean_days_check
        self.tool = clean_days_check
        self.dir = tempfile.TemporaryDirectory(prefix="p11c-")
        self.addCleanup(self.dir.cleanup)
        self.first = day_start("2026-12-01")                                                    # seven days: 01-12 to 07-12
        self.runs = [{"now": self.first + h * H + 420, "exit": 0} for h in range(7 * 24)]       # the clock at :07 of every hour
        self.drift = []

    def write(self, name, lines):
        p = Path(self.dir.name, name)
        p.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
        return str(p)

    def check(self, *more, runs=True):
        out = io.StringIO()
        args = ["--drift-log", self.write("drift.jsonl", self.drift), "--until", "2026-12-07", *more]
        if runs:
            args += ["--runs", self.write("tick.jsonl", self.runs)]
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = self.tool.main(args)
        return code, [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]

    def test_seven_days_every_hour_run_and_nothing_unexplained_is_clean(self):
        self.drift = [{"key": "1712:status", "hour": (self.first + 30 * H) // H, "explained": True}]      # a diff with its reason does not spoil a day
        code, days = self.check()
        self.assertEqual((code, len(days), [d["clean"] for d in days]), (0, 7, [True] * 7), days)
        self.assertEqual((days[0]["date"], days[-1]["date"], days[1]["diffs"], days[1]["runs"]), ("2026-12-01", "2026-12-07", 1, 24))

    def test_one_unexplained_diff_or_one_unread_hour_is_not_clean(self):
        self.drift = [{"key": "1712:status", "hour": (self.first + 2 * 24 * H + 5 * H) // H},                                  # day 3: unexplained
                      {"key": "not-checked:github:x", "line": "NOT CHECKED: github", "hour": (self.first + 4 * 24 * H) // H}]  # day 5: a read that failed
        code, days = self.check()
        self.assertEqual((code, [d["date"][-2:] for d in days if not d["clean"]]), (1, ["03", "05"]), days)
        self.assertEqual((days[2]["unexplained"], days[4]["not_checked"]), (1, 1))

    def test_an_hour_the_clock_did_not_run_is_not_clean(self):
        """An empty drift log proves nothing by itself: a clean hour writes no drift line, and so does a clock that is off."""
        del self.runs[3 * 24 + 10]                                                               # day 4, 10:07 missing
        self.runs[5 * 24 + 2]["exit"] = 2                                                        # day 6, 02:07 could not run
        code, days = self.check()
        self.assertEqual((code, [(d["date"][-2:], d["runs"]) for d in days if not d["clean"]]), (1, [("04", 23), ("06", 23)]), days)
        code, days = self.check(runs=False)                                                      # no run lines given: nothing is proved
        self.assertEqual((code, [d["clean"] for d in days], days[0]["runs"]), (1, [False] * 7, "not checked"), days)

    def test_a_line_that_cannot_be_counted_is_never_skipped(self):
        """Own review: a difference whose hour is not a whole number was dropped and its day read clean; exit false or 0.0 counted as a good run."""
        hour = (self.first + 5 * H) // H
        for bad in ({"key": "a", "hour": float(hour)}, {"key": "a", "hour": str(hour)}, {"key": "a"}, {"key": "a", "hour": True},
                    {"key": "a", "hour": hour, "explained": "false"}):
            self.drift = [bad]
            self.assertEqual(self.check(), (2, []), bad)
        self.drift = []
        for bad in (False, 0.0, "0", None):
            self.runs[30]["exit"] = bad
            code, days = self.check()
            self.assertEqual((code, days[1]["runs"], days[1]["clean"]), (1, 23, False), bad)
        self.runs[30]["exit"] = 0
        self.runs.append({"now": self.runs[30]["now"] + 60, "exit": 2})                          # a failed run is not made good by another run of its hour
        self.assertEqual(self.check()[1][1]["runs"], 23)
        self.runs[-1] = {"now": float(self.first), "exit": 0}
        self.assertEqual(self.check(), (2, []))

    def test_the_hours_at_the_edges_belong_to_their_own_day(self):
        self.drift = [{"key": "a", "hour": (self.first + 24 * H) // H}, {"key": "b", "hour": (self.first + 3 * 24 * H - 1) // H}]   # 02-12 00:xx and 03-12 23:xx
        code, days = self.check()
        self.assertEqual((code, [d["date"][-2:] for d in days if not d["clean"]]), (1, ["02", "03"]), days)
        code, days = self.check("--days", "1")                                                   # the last day alone
        self.assertEqual((code, [d["date"] for d in days]), (0, ["2026-12-07"]))

    def test_what_cannot_be_read_is_exit_2(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            missing = self.tool.main(["--drift-log", str(Path(self.dir.name, "none.jsonl")), "--until", "2026-12-07"])
            bad_day = self.tool.main(["--drift-log", self.write("drift.jsonl", []), "--until", "07-12-2026"])
            Path(self.dir.name, "broken.jsonl").write_text("{not json\n")
            broken = self.tool.main(["--drift-log", str(Path(self.dir.name, "broken.jsonl")), "--until", "2026-12-07"])
            Path(self.dir.name, "deep.jsonl").write_text("[" * 100000 + "\n")
            deep = self.tool.main(["--drift-log", str(Path(self.dir.name, "deep.jsonl")), "--until", "2026-12-07"])
            no_runs = self.tool.main(["--drift-log", self.write("drift.jsonl", []), "--until", "2026-12-07", "--runs", str(Path(self.dir.name, "none.jsonl"))])
            Path(self.dir.name, "list.jsonl").write_text("[1]\n")
            not_object = self.tool.main(["--drift-log", str(Path(self.dir.name, "list.jsonl")), "--until", "2026-12-07"])
        self.assertEqual((missing, bad_day, broken, deep, no_runs, not_object, out.getvalue()), (2, 2, 2, 2, 2, 2, ""))


class RollbackDrill(unittest.TestCase):
    """The rollback step of docs/p11-cutover/steps.md on a scratch ledger: the copy taken before the import is put back and the ledger's own checks agree."""

    def setUp(self):
        from bifrost import dume
        self.dume = dume
        self.dir = tempfile.TemporaryDirectory(prefix="p11r-")
        self.addCleanup(self.dir.cleanup)
        self.path = str(Path(self.dir.name, "ledger.db"))

    def put(self, n):
        gw = self.dume.Gateway(self.path, now=lambda: 1795000000 + n)
        try:
            got = gw.append({"ticket": str(n), "seq": 1, "source": "engine", "source_id": "t-%d" % n, "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                             "actor": "dume-bot", "role": "Engine", "ts": 1795000000 + n})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def cmd(self, what):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = self.dume.main([self.path, what])
        return code, out.getvalue().strip()

    def test_the_copy_put_back_is_the_ledger_of_before_only_with_its_backup_file(self):
        import shutil
        self.put(1)
        self.put(2)
        before = self.cmd("checksum")
        kept = Path(self.dir.name, "kept")
        kept.mkdir()
        for name in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(Path(self.dir.name, name), kept / name)
        self.put(3)                                                                              # the import that is rolled back
        self.assertNotEqual(self.cmd("checksum"), before)
        shutil.copy2(kept / "ledger.db", self.path)                                              # the ledger file alone: the backup file is ahead of it
        self.assertEqual((self.cmd("checksum"), self.cmd("verify-backup")[0]), (before, 1))
        shutil.copy2(kept / "ledger.db.backup.jsonl", self.path + ".backup.jsonl")               # both files: every check agrees
        self.assertEqual((self.cmd("checksum"), self.cmd("verify-backup")[0], self.cmd("selfcheck")[0], self.cmd("rebuild")[0]), (before, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
