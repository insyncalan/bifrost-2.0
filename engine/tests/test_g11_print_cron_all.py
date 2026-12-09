"""Row 2033: --print-cron of feed_events, shadow_daily, drift_daily, ledger_recompute_daily and board_apply.
Each tool is run for real as a child process in an empty folder; the line must be one cron line, nothing may be written, and its minute must be the go-live doc minute."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import heartbeat  # noqa: E402

JOBS = ("feed_events", "shadow_daily", "drift_daily", "ledger_recompute_daily", "board_apply")
DOC = os.path.join(ROOT, "docs", "bifrost-go-live.md")


def print_cron(job):
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as beats:      # the beat of the wrapper goes to its own folder, as in the other print-cron tests
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", job + ".py"), "--print-cron"], capture_output=True, text=True,
                           cwd=home, env={"PATH": os.environ.get("PATH", ""), "HOME": home, "BIFROST_HEARTBEATS": os.path.join(beats, "hb.jsonl")}, timeout=60)
        made = sorted(os.listdir(home))
    return r, made


def doc_lines():
    """{job: the crontab-block line of the go-live doc}"""
    with open(DOC) as f:
        text = f.read()
    block = text.split("<!-- crontab-block-start -->")[1].split("<!-- crontab-block-end -->")[0]
    out = {}
    for ln in block.splitlines():
        m = re.search(r"# (\w+)$", ln)
        if m:
            out[m.group(1)] = ln
    return out


class PrintCronAll(unittest.TestCase):
    def test_each_tool_prints_one_cron_line(self):
        for job in JOBS:
            with self.subTest(job=job):
                r, made = print_cron(job)
                self.assertEqual((r.returncode, r.stderr), (0, ""), r)
                lines = r.stdout.splitlines()
                self.assertEqual(len(lines), 1, lines)
                f = lines[0].split()
                self.assertEqual(f[2:5], ["*", "*", "*"], lines[0])
                self.assertEqual(f[5], "python3", lines[0])
                self.assertTrue(f[6].endswith("/tools/%s.py" % job), lines[0])
                for tok in ("--apply", "--live", "--send", "--db"):
                    self.assertNotIn(tok, f, tok)
                self.assertEqual(made, [], "printing wrote a file")

    def test_minute_matches_the_go_live_doc(self):
        docs = doc_lines()
        for job in JOBS:
            with self.subTest(job=job):
                r, _ = print_cron(job)
                self.assertEqual(r.returncode, 0, r)
                printed = r.stdout.split()
                doc = docs[job].split()
                self.assertEqual(printed[:5], doc[:5], (r.stdout, docs[job]))
                self.assertEqual(" ".join(printed[:2]), heartbeat.JOBS[job]["at"], job)


if __name__ == "__main__":
    unittest.main()
