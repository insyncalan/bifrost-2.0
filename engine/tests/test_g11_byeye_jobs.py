"""Row 2061 (G11): byeye_tick is a heartbeat.JOBS key (3600 s) and run as a script it writes one beat under its own name. Temp files only; no KV, GitHub or runner."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import heartbeat  # noqa: E402

TOOL = os.path.join(HERE, "..", "..", "tools", "byeye_tick.py")


class Jobs(unittest.TestCase):
    def test_byeye_tick_is_a_jobs_key_with_a_3600_s_interval(self):
        self.assertIn("byeye_tick", heartbeat.JOBS)
        self.assertEqual(heartbeat.JOBS["byeye_tick"]["interval"], 3600)

    def test_byeye_tick_main_beats_once_under_its_own_name(self):
        d = tempfile.mkdtemp()
        beats = os.path.join(d, "beats.jsonl")
        env = dict(os.environ, BIFROST_HEARTBEATS=beats, HOME=d)
        p = subprocess.run([sys.executable, "-B", TOOL, "--kv"], env=env, capture_output=True, timeout=60)      # missing required args: exit 2 = a fail beat
        self.assertEqual(p.returncode, 2)
        with open(beats, encoding="utf-8") as fh:
            lines = [json.loads(x) for x in fh.read().splitlines()]
        self.assertEqual([(b["job"], b["result"]) for b in lines], [("byeye_tick", "fail")])


if __name__ == "__main__":
    unittest.main()
