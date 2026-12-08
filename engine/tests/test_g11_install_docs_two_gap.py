"""G11 row 2034 gap (AP2): each install doc's cron line is compared with the line the tool really prints from `--print-cron --checkout /CHECKOUT` (run as the cron would run it, a subprocess). The first test of the row fell back to a line built from heartbeat.JOBS because it passed `--db` and `--checkout` together, which --print-cron refuses. LIMIT: the tower crontab, the tower python and the live ledger or board are NOT CHECKED."""
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
JOBS = {
    "ledger_recompute_daily": (ROOT / "docs" / "ledger-recompute-install.md", "--db LEDGER"),
    "board_apply": (ROOT / "docs" / "board-apply-install.md", "--kv --board-json ITEMS.json"),
}


def printed(job):
    env = {k: v for k, v in os.environ.items() if k != "BIFROST_HEARTBEATS"}
    p = subprocess.run([sys.executable, str(ROOT / "tools" / (job + ".py")), "--print-cron", "--checkout", "/CHECKOUT"], capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, [l for l in p.stdout.splitlines() if re.match(r"^[0-9*]", l)]


class RealPrintCron(unittest.TestCase):
    def test_the_real_print_cron_line_plus_the_tool_arguments_is_the_doc_line(self):
        for job, (doc, args) in JOBS.items():
            rc, lines = printed(job)
            self.assertEqual((job, rc, len(lines)), (job, 0, 1), lines)      # the tool has the flag: no fallback
            want = lines[0].replace("/CHECKOUT/", "CHECKOUT/") + " " + args
            got = [l.strip() for l in doc.read_text().splitlines() if re.match(r"^\s*[0-9*]", l) and "/tools/" in l]
            self.assertEqual(got, [want], job)
            self.assertNotIn("--apply", got[0])

    def test_the_docs_no_longer_say_the_flag_is_missing(self):
        for job, (doc, _a) in JOBS.items():
            text = doc.read_text()
            self.assertNotIn("has no `--print-cron` on main yet", text, job)
            self.assertIn("--print-cron", text, job)


if __name__ == "__main__":
    unittest.main()
