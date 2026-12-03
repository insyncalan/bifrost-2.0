"""Row 2028 (G11): docs/bifrost-go-live.md lists every job with its owner and states the install order and the dry gate."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from engine.bifrost import heartbeat  # noqa: E402
import shadow_report  # noqa: E402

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


    def test_every_tool_and_install_doc_path_exists(self):
        for job, c in rows().items():
            tool = c[HEAD.index("tool")].strip("`")
            self.assertTrue((ROOT / tool).is_file(), "%s: %s" % (job, tool))
            doc = c[HEAD.index("install doc")].strip("`")
            if doc != "none":
                self.assertTrue((ROOT / doc).is_file(), "%s: %s" % (job, doc))

    def test_the_print_cron_cell_matches_the_tool_source(self):
        for job, c in rows().items():
            src = (ROOT / c[HEAD.index("tool")].strip("`")).read_text(encoding="utf-8")
            self.assertIn(c[HEAD.index("print-cron")], ("yes", "no"), job)
            self.assertEqual(c[HEAD.index("print-cron")] == "yes", "--print-cron" in src, job)

    def test_a_switch_that_points_to_an_install_doc_has_one(self):
        for job, c in rows().items():
            if "see install doc" in c[HEAD.index("switch")]:
                self.assertNotEqual(c[HEAD.index("install doc")], "none", job)

    def test_the_job_count_in_the_doc_is_the_jobs_count(self):
        m = re.search(r"JOBS \((\d+) jobs\)", text())
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), len(heartbeat.JOBS))

    def test_the_dry_gate_says_what_shadow_report_covers(self):
        gate = text().split("## Install order", 1)[1]
        self.assertIn("%d ticks" % len(shadow_report.NAMES), gate)
        for p in shadow_report.PROFILES:
            self.assertIn(p[3], gate, p[0])
        for job in heartbeat.JOBS:
            if job not in [p[3] for p in shadow_report.PROFILES]:
                self.assertIn(job, gate.split("not covered", 1)[-1], job)


if __name__ == "__main__":
    unittest.main()
