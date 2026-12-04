"""Row 2081 (G11): CI runs only on a ready pull request. Parses the workflow and Mergify text (standard library, no network)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = (ROOT / ".github" / "workflows" / "bifrost-ci.yml").read_text().splitlines()
MERGIFY = (ROOT / ".mergify.yml").read_text().splitlines()
DRAFT_IF = "if: github.event.pull_request.draft == false || startsWith(github.head_ref, 'mergify/merge-queue/')"


def block(lines, start_re, indent):
    """Lines under the first line matching start_re (at `indent`), until the next line at or below that indent."""
    out, inside = [], False
    for ln in lines:
        if not inside:
            inside = re.fullmatch(" " * indent + start_re, ln) is not None
            continue
        if ln.strip() and len(ln) - len(ln.lstrip()) <= indent:
            break
        out.append(ln)
    return out


class Triggers(unittest.TestCase):
    def setUp(self):
        self.on = block(WORKFLOW, r"on:", 0)

    def test_push_to_main_is_kept(self):  # owner ruling 03-12 ~18:35: keep push to main
        self.assertGreater(len(self.on), 0)
        self.assertEqual([ln for ln in self.on if re.match(r"\s*push\s*:", ln)], ["  push:"])
        self.assertEqual(block(self.on, r"push:", 2), ["    branches: [main]"])

    def test_pull_request_types_are_exactly_the_four(self):
        text = "\n".join(self.on)
        m = re.search(r"types:\s*\[([^\]]*)\]", text)
        self.assertIsNotNone(m, "no types list under pull_request")
        types = [t.strip() for t in m.group(1).split(",") if t.strip()]
        self.assertEqual(sorted(types), sorted(["opened", "synchronize", "reopened", "ready_for_review"]))
        self.assertEqual(len(types), 4)


class Jobs(unittest.TestCase):
    def test_every_job_skips_a_draft_pull_request(self):
        jobs = block(WORKFLOW, r"jobs:", 0)
        names = [ln.strip()[:-1] for ln in jobs if re.fullmatch(r"  [A-Za-z0-9_-]+:", ln)]
        self.assertEqual(names, ["engine", "scan"])
        for n in names:
            body = block(jobs, n + ":", 2)
            job_level = [ln.strip() for ln in body if len(ln) - len(ln.lstrip()) == 4]
            self.assertIn(DRAFT_IF, job_level, n)


    def test_condition_lets_mergify_batch_prs_run(self):
        self.assertIn("mergify/merge-queue/", DRAFT_IF)
        self.assertEqual(sum(1 for ln in WORKFLOW if ln.strip() == DRAFT_IF), 2)


class Gate(unittest.TestCase):
    def test_mergify_gate_is_unchanged(self):
        q = block(MERGIFY, r"queue_conditions:", 4)
        m = block(MERGIFY, r"merge_conditions:", 4)
        self.assertEqual([c for c in q if "check-success = engine" in c].__len__(), 1)
        self.assertEqual([c for c in m if "check-success = engine" in c].__len__(), 1)
        self.assertIn("      - -draft", q)


if __name__ == "__main__":
    unittest.main()
