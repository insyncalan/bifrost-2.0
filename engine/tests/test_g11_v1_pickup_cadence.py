"""Row 1973 (G11 V1 gap P-pickup-cadence): pickup_tick_run runs every 5 minutes: the install doc cron line and the heartbeat JOBS interval.
Reads the doc and heartbeat.JOBS only; nothing is run, nothing is written."""
import re
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "pickup-tick-install.md"
THIS = Path(__file__).resolve()
CRON = re.compile(r"(?m)^ {4}(\S+ \S+ \S+ \S+ \S+) (flock .*pickup_tick_run\.py.*)$")


def doc():
    return DOC.read_text(encoding="utf-8")


def cron_lines():
    return CRON.findall(doc())


class Doc(unittest.TestCase):
    def test_the_cron_line_is_every_5_minutes_with_flock(self):
        lines = cron_lines()
        self.assertEqual(len(lines), 1)                                  # 1 cron line
        when, rest = lines[0]
        self.assertEqual(when, "*/5 * * * *")
        self.assertIn("flock -n ", rest)
        self.assertIn("timeout -k 10 600 ", rest)
        self.assertNotIn("--apply", rest)
        self.assertNotIn("at minute 25 of every hour", doc())

    def test_apply_is_still_a_person_decision(self):
        text = doc()
        self.assertIn("Going live is typing `--apply` into the crontab line by a person, after the quote and the 3 clean dry runs exist.", text)
        self.assertIn("Rule: 3 clean dry runs in a row before a live run", text)


class Jobs(unittest.TestCase):
    def test_pickup_tick_run_interval_is_300(self):
        job = heartbeat.JOBS["pickup_tick_run"]
        self.assertEqual(job["interval"], 300)
        self.assertEqual(job["schedule"], "every 5 minutes")
        self.assertEqual((job["at"], job["tz"]), ("3-58/5 *", "UTC"))

    def test_doc_cadence_equals_the_heartbeat_interval(self):
        when = cron_lines()[0][0]
        m = re.fullmatch(r"\*/(\d+) \* \* \* \*", when)
        self.assertIsNotNone(m, when)
        self.assertEqual(int(m.group(1)) * 60, heartbeat.JOBS["pickup_tick_run"]["interval"])

    def test_honesty_check_passes_on_the_branch(self):
        """What the honesty gate looks at, for this row's file: no skip or expected failure added; the 5 tests are all there."""
        src = THIS.read_text(encoding="utf-8")
        body = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body.split("def test_honesty")[0]))
        self.assertEqual(len(re.findall(r"(?m)^    def test_", src)), 5)


if __name__ == "__main__":
    unittest.main()
