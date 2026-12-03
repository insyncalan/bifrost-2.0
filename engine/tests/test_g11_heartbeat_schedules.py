"""Row 2029 (G11): every heartbeat job has a real schedule, the go-live crontab block matches it, and writers of one state file never share a minute."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import heartbeat  # noqa: E402

DOC = os.path.join(HERE, "..", "..", "docs", "bifrost-go-live.md")


def _field(text, lo, hi):
    """The set of values of one cron field: n, a-b, a-b/s, */s, *, comma lists."""
    out = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\*|\d+(?:-\d+)?)(?:/(\d+))?", part)
        if not m:
            raise ValueError("bad cron field %r" % text)
        rng, step = m.group(1), int(m.group(2) or 1)
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = map(int, rng.split("-"))
        else:
            a = b = int(rng)
            if m.group(2):
                b = hi
        out.update(v for v in range(a, b + 1, step) if lo <= v <= hi)
    return out


def minutes_hours(at):
    mi, hr = at.split()
    return _field(mi, 0, 59), _field(hr, 0, 23)


def clashes(jobs, writes):
    """[(file, job1, job2)] where two jobs that write one file can run in the same minute of the same hour."""
    by_file = {}
    for job, files in writes.items():
        for f in files:
            by_file.setdefault(f, []).append(job)
    bad = []
    for f, js in sorted(by_file.items()):
        for i, a in enumerate(js):
            for b in js[i + 1:]:
                (ma, ha), (mb, hb) = minutes_hours(jobs[a]["at"]), minutes_hours(jobs[b]["at"])
                if ma & mb and ha & hb:
                    bad.append((f, a, b))
    return bad


def block_lines():
    with open(DOC) as f:
        text = f.read()
    m = re.search(r"<!-- crontab-block-start -->\n```\n(.*?)\n```\n<!-- crontab-block-end -->", text, re.S)
    return m.group(1).splitlines() if m else []


class HeartbeatSchedules(unittest.TestCase):
    def test_no_job_has_an_unset_schedule(self):
        """AP1: 0 keys with at None; each at is a parseable 'MINUTE HOUR'."""
        unset = [j for j, v in heartbeat.JOBS.items() if v["at"] is None]
        self.assertEqual(unset, [])
        for j, v in heartbeat.JOBS.items():
            self.assertIsInstance(v["at"], str, j)
            mi, hr = minutes_hours(v["at"])
            self.assertTrue(mi and hr, j)

    def test_the_crontab_block_matches_the_schedules(self):
        """AP2: one line per job in the go-live doc, its minute (and hour) equal to the job's at."""
        lines = block_lines()
        self.assertEqual(len(lines), len(heartbeat.JOBS))
        seen = {}
        for ln in lines:
            m = re.match(r"^(\S+) (\S+) \* \* \* python3 CHECKOUT/tools/(\w+)\.py .*# (\w+)$", ln)
            self.assertTrue(m, ln)
            self.assertEqual(m.group(3), m.group(4), ln)
            self.assertNotIn(m.group(4), seen, "twice: " + ln)
            seen[m.group(4)] = "%s %s" % (m.group(1), m.group(2))
        self.assertEqual(set(seen), set(heartbeat.JOBS))
        for j, v in heartbeat.JOBS.items():
            self.assertEqual(seen[j], v["at"], j)

    def test_writers_of_one_file_do_not_share_a_minute(self):
        """AP3: 0 clashes among jobs that write the same state file."""
        self.assertEqual(clashes(heartbeat.JOBS, heartbeat.WRITES), [])
        self.assertTrue(set(heartbeat.WRITES) <= set(heartbeat.JOBS))

    def test_the_clash_check_sees_a_clash(self):
        jobs = {"a": {"at": "*/10 *"}, "b": {"at": "0-50/10 *"}, "c": {"at": "3-53/10 *"}}
        self.assertEqual(clashes(jobs, {"a": ("x",), "b": ("x",), "c": ("x",)}), [("x", "a", "b")])


if __name__ == "__main__":
    unittest.main()
