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
            m = re.match(r"^(\S+) (\S+) \* \* \* python3 CHECKOUT/tools/(\w+)\.py # (\w+)$", ln)
            self.assertTrue(m, ln)
            self.assertEqual(m.group(3), m.group(4), ln)
            self.assertNotIn(m.group(4), seen, "twice: " + ln)
            seen[m.group(4)] = "%s %s" % (m.group(1), m.group(2))
        self.assertEqual(set(seen), set(heartbeat.JOBS))
        for j, v in heartbeat.JOBS.items():
            self.assertEqual(seen[j], v["at"], j)

    def test_writers_of_one_file_do_not_share_a_minute(self):
        """AP3: 0 clashes among jobs whose tools name the same state file; the file map is derived from the tools' source for ALL jobs."""
        w = heartbeat.writes()
        self.assertEqual(set(w), set(heartbeat.JOBS))
        self.assertEqual([j for j, v in w.items() if v is None], [], "a tool file could not be read: NOT CHECKED")
        self.assertGreaterEqual(sum(1 for v in w.values() if v), 15)    # the derivation finds files, it is not silently empty
        self.assertEqual(clashes(heartbeat.JOBS, w), [])

    def test_the_clash_check_fails_when_every_job_shares_one_minute(self):
        """AP3 is not vacuous: the same derived map with every job at minute 5 of every hour clashes."""
        mutated = {j: dict(v, at="5 *") for j, v in heartbeat.JOBS.items()}
        self.assertNotEqual(clashes(mutated, heartbeat.writes()), [])

    def test_the_clash_check_sees_a_clash(self):
        jobs = {"a": {"at": "*/10 *"}, "b": {"at": "0-50/10 *"}, "c": {"at": "3-53/10 *"}}
        self.assertEqual(clashes(jobs, {"a": ("x",), "b": ("x",), "c": ("x",)}), [("x", "a", "b")])

    def test_dubai_time_of_the_new_schedule_format(self):
        """panel.dubai_hhmm reads the 'MINUTE HOUR' at; a job that runs many times a day has no single time."""
        from bifrost import panel
        self.assertEqual(panel.dubai_hhmm("59 23"), "03:59")
        self.assertEqual(panel.dubai_hhmm("0 8,20"), "12:00,00:00")
        self.assertEqual(panel.dubai_hhmm("03:57"), "07:57")
        self.assertEqual(panel.dubai_hhmm("7 *"), panel.NC)
        self.assertEqual(panel.dubai_hhmm("*/5 *"), panel.NC)
        self.assertEqual(panel.dubai_hhmm(None), panel.NC)
        rows = {r["job"]: r["scheduled_dubai"] for r in panel.pipeline_rows("/nonexistent/hb.jsonl")}
        self.assertEqual(rows["shadow_daily"], "03:59")
        self.assertEqual(rows["cut_run"], "12:00,00:00")


    def test_dubai_time_rejects_stray_whitespace(self):
        from bifrost import panel
        for bad in ("59 23\n", " 59 23", "59 23 ", "59  23"):
            self.assertEqual(panel.dubai_hhmm(bad), panel.NC, repr(bad))

    def test_unchecked_jobs_states_the_gap_and_is_derived_from_writes(self):
        w = heartbeat.writes()
        got = heartbeat.unchecked_jobs()
        self.assertEqual(got, tuple(sorted(j for j, f in w.items() if not f)))
        self.assertTrue(got)
        self.assertIn("rework_tick", got)

    def test_go_live_doc_lists_exactly_the_unchecked_jobs(self):
        """The crontab paragraph of docs/bifrost-go-live.md names the same jobs as heartbeat.unchecked_jobs(), and the rework pair."""
        import re
        from pathlib import Path
        doc = (Path(__file__).resolve().parents[2] / "docs" / "bifrost-go-live.md").read_text(encoding="utf-8")
        m = re.search(r"heartbeat\.unchecked_jobs\(\)`: ([a-z_, ]+)\)", doc)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(sorted(x.strip() for x in m.group(1).split(","))), heartbeat.unchecked_jobs())
        self.assertIn("rework_tick and rework_tick_run are a known shared-minute pair", doc)
        self.assertIn("installed dry first", doc)


if __name__ == "__main__":
    unittest.main()
