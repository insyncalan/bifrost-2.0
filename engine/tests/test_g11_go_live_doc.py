"""Row 2028 (G11): docs/bifrost-go-live.md lists every job with its owner and states the install order and the dry gate."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.bifrost import heartbeat  # noqa: E402

DOC = ROOT / "docs" / "bifrost-go-live.md"
OUTSIDE_JOBS = ("build_progress_tick", "live_gates_run")
HEAD = ["job", "tool", "install doc", "print-cron", "switch", "owner", "now"]


def text():
    return DOC.read_text(encoding="utf-8")


def rows():
    out = {}
    for ln in text().splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if ln.startswith("|") and len(cells) == len(HEAD) and cells[0] not in ("job",) and not set(cells[0]) <= set("-: "):
            out[cells[0].strip("`")] = cells
    return out


class GoLiveDoc(unittest.TestCase):
    def test_every_job_is_listed(self):
        r = rows()
        for job in list(heartbeat.JOBS) + list(OUTSIDE_JOBS):
            self.assertIn(job, r, job)
            self.assertTrue(all(c for c in r[job]), job)

    def test_the_order_and_the_dry_gate_are_stated(self):
        t = text()
        self.assertIn("Install order", t)
        self.assertRegex(t, r"dry first")
        self.assertIn("3 clean dry runs", t)
        self.assertIn("tools/shadow_report.py", t)

    def test_every_switch_has_an_owner(self):
        r = rows()
        self.assertTrue(r)
        for job, c in r.items():
            owner = c[HEAD.index("owner")]
            self.assertTrue(owner, job)
            self.assertNotRegex(owner.lower(), r"builder|none|^-$", job)


if __name__ == "__main__":
    unittest.main()
