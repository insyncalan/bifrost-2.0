"""Row 2032 (G13 V4): the dry cron line of tools/release_tick_run.py and its shadow run have a named caller in the go-live doc (docs/release-tick-install.md).
Nothing real runs: --print-cron only prints, the shadow run gets a handed-in subprocess call, no KV, no GitHub, no crontab."""
import datetime
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import release_tick_run  # noqa: E402

DOC = os.path.join(ROOT, "docs", "release-tick-install.md")
NOW = datetime.datetime(2026, 12, 3, 12, 20, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
DOC_LINE = "    20 * * * * flock -n STATE/release-tick-run.cron.lock timeout -k 10 900 PYTHON CHECKOUT/tools/release_tick_run.py --state-dir STATE --repo-dir CHECKOUT >> LOGS/release-tick.out 2>&1 || echo \"NOT CHECKED: release-tick did not run or did not finish (lock held, timeout or error)\" >> LOGS/release-tick.out"


def doc():
    with open(DOC, encoding="utf-8") as f:
        return f.read()


def printed():
    lines = []
    rc = release_tick_run.main(["--print-cron", "--state-dir", "STATE", "--repo-dir", "CHECKOUT", "--python", "PYTHON", "--logs-dir", "LOGS"], out=lines.append)
    return rc, lines


class Cron(unittest.TestCase):
    def test_print_cron_prints_one_line(self):
        rc, lines = printed()
        self.assertEqual(rc, 0)
        jobs = [ln for ln in lines if not ln.startswith("#")]
        self.assertEqual(len(lines), 2)                       # the one-time mkdir comment, then ONE crontab line
        self.assertEqual(len(jobs), 1)
        minute = jobs[0].split()[0]
        self.assertEqual(minute, str(release_tick_run.CRON_MINUTE))
        self.assertEqual(jobs[0].split()[1:5], ["*", "*", "*", "*"])
        self.assertEqual("    " + jobs[0], DOC_LINE)   # the doc carries this exact line, minute included
        self.assertEqual(doc().split("\n").count(DOC_LINE), 1)
        for flag in ("--apply", "--send", "CRON_TZ"):
            self.assertNotIn(flag, jobs[0])

    def test_install_doc_names_switch_and_owner(self):
        text = doc()
        m = re.search(r"(?ms)^## Go-live: dry first, one switch, one owner[^\n]*\n(.*?)(?=^## |\Z)", text)
        self.assertIsNotNone(m, "section missing")
        sec = m.group(1)
        self.assertEqual(len(re.findall(r"`STATE/release-tick\.apply`", sec)), 1)    # the one switch
        self.assertIn("dry first", sec)
        self.assertIn("the release owner (Jarvis)", sec)                              # the one owner
        self.assertIn("not the builder", sec)
        self.assertLess(sec.index("dry"), sec.index("release-tick.apply"))            # dry is said before the switch
        self.assertIn("3 clean", sec)


class Shadow(unittest.TestCase):
    def go(self, switch):
        calls, lines = [], []
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "cut.json"), "w").close()
            if switch:
                open(os.path.join(d, "release-tick.apply"), "w").close()

            def fake(argv, timeout, env):
                calls.append(list(argv))
                return 0, "release_cut kv dry-run tag=v2.0.1 writes=0 events=0 requests=0 publish=none filings=0 alerts=0 not_checked=0 kv_not_checked=0"
            rc = release_tick_run.main(["--state-dir", d, "--repo-dir", d], run=fake, now=NOW, out=lines.append)
        return rc, calls, lines

    def test_the_line_as_installed_runs_dry_and_the_run_line_says_clean(self):
        rc, calls, lines = self.go(False)
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 1)
        for flag in ("--apply", "--send"):
            self.assertNotIn(flag, calls[0])
        self.assertRegex(lines[-1], r"^release-tick-run 2026-12-03 12:20 mode=dry exit=0 writes=0 kv_not_checked=0 clean=yes$")

    def test_only_the_switch_file_turns_the_same_line_live(self):
        rc, calls, lines = self.go(True)
        self.assertEqual(rc, 0)
        self.assertIn("--apply", calls[0])
        self.assertRegex(lines[-1], r"mode=apply .* clean=-$")


if __name__ == "__main__":
    unittest.main()
