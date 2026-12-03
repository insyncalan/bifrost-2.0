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


STUB = """
import os
def main(argv=None):
    return int(os.environ["FAKE_CODE"])
"""


def run_with_exit(code):
    """Runs the REAL __main__ block of tools/byeye_tick.py (its heartbeat wrapper) with main() swapped for one that returns `code`; -> (process exit code, beats)."""
    d = tempfile.mkdtemp()
    beats = os.path.join(d, "beats.jsonl")
    with open(TOOL, encoding="utf-8") as fh:
        src = fh.read()
    head, tail = src.split('if __name__ == "__main__":', 1)
    driver = os.path.join(d, "drv.py")
    with open(driver, "w", encoding="utf-8") as fh:
        fh.write("import sys\nsys.argv = [%r]\nsrc = %r\nexec(compile(src, %r, 'exec'), {'__name__': '__main__', '__file__': %r})\n"
                 % (TOOL, head + STUB + 'if __name__ == "__main__":' + tail, TOOL, TOOL))
    env = dict(os.environ, BIFROST_HEARTBEATS=beats, HOME=d, FAKE_CODE=str(code))
    p = subprocess.run([sys.executable, "-B", driver], env=env, capture_output=True, timeout=60)
    with open(beats, encoding="utf-8") as fh:
        return p.returncode, [json.loads(x)["result"] for x in fh.read().splitlines()]


class Exit1(unittest.TestCase):
    def test_exit_1_a_refused_reader_beats_ok_and_the_exit_code_stays_1(self):
        self.assertEqual(run_with_exit(1), (1, ["ok"]))

    def test_exit_2_not_checked_beats_fail_and_the_exit_code_stays_2(self):
        self.assertEqual(run_with_exit(2), (2, ["fail"]))

    def test_exit_0_beats_ok(self):
        self.assertEqual(run_with_exit(0), (0, ["ok"]))


if __name__ == "__main__":
    unittest.main()
