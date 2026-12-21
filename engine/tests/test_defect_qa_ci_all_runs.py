"""Row 2410 (Bifrost Defect): the CI intake of tools/qa_server/qa_run.sh read only the newest workflow run of the head (`.workflow_runs[0]`), so a red job of another workflow (Scan) or of an older run was never seen.
It now reads ALL workflow runs of the exact head (newest first); per job NAME the newest run's job wins; a failed `gh` call for any run is not_checked, never a pass.
Offline: a fake `gh` that answers several run ids (FAKE_GH_RUN_IDS, newest first) and a jobs file per run id (FAKE_GH_JOBS_DIR/<id>.json; <id>.fail makes that call exit 1).
QA_RUN_SCRIPT_UNDER_TEST points at a broken copy (red-first checks only)."""
import json
import os
import subprocess
import unittest

from tests import test_w5_5e_qa_run_pr_path as base

FAKE_GH = r'''#!/bin/bash
echo "$@" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "repo clone") git clone -q "$FAKE_GH_ORIGIN" "$4"; exit $?;;
  "pr checkout") git checkout -q pr; exit $?;;
  "api repos/"*)
    case "$2" in
      */actions/runs?head_sha=*) [ -n "${FAKE_GH_RUNS_FAIL:-}" ] && exit 1; for i in $FAKE_GH_RUN_IDS; do echo "$i"; done; exit 0;;
      */actions/runs/*/jobs) id=$(basename "$(dirname "$2")"); [ -f "$FAKE_GH_JOBS_DIR/$id.fail" ] && exit 1; cat "$FAKE_GH_JOBS_DIR/$id.json"; exit 0;;
    esac;;
esac
exit 1
'''
job = base.job


class AllRuns(unittest.TestCase):
    setUp = base.QaRunPrPath.setUp
    write = base.QaRunPrPath.write
    ci_txt = base.QaRunPrPath.ci_txt

    def runs(self, runs, fail=(), **extra):
        """runs: [(id, [jobs])] newest first"""
        with open(os.path.join(self.bindir, "gh"), "w") as fh:
            fh.write(FAKE_GH)
        jd = os.path.join(self.tmp.name, "jobsdir")
        os.makedirs(jd, exist_ok=True)
        for i, jobs in runs:
            with open(os.path.join(jd, "%s.json" % i), "w") as fh:
                json.dump(jobs, fh)
        for i in fail:
            open(os.path.join(jd, "%s.fail" % i), "w").close()
        env = dict(os.environ, PATH=self.bindir + os.pathsep + os.environ["PATH"], QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=self.gate, HONESTY=self.honesty,
                   FAKE_GH_LOG=self.log, FAKE_GH_ORIGIN=self.origin, FAKE_GH_JOBS_DIR=jd, FAKE_GH_RUN_IDS=" ".join(str(i) for i, _ in runs), **extra)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", base.SCRIPT, "7"], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()

    def ci_json(self):
        with open(os.path.join(self.tmp.name, "runs", "facts", "7-" + self.head[:8], "ci_runs.json")) as fh:
            return json.load(fh)

    def test_ap1_a_red_job_of_another_workflow_run_is_qa_failed_ci(self):
        rc, out = self.runs([(300, [job("lint"), job("unit tests")]), (200, [job("scan", conclusion="failure")])])
        self.assertEqual((rc, out), (1, "QA 7 %s QA_FAILED ci" % self.head[:8]))
        self.assertEqual(self.ci_txt(), "fail")

    def test_ap2_all_runs_green_is_ci_pass_and_the_old_run_is_read_too(self):
        rc, out = self.runs([(300, [job("lint")]), (200, [job("scan")])])
        self.assertEqual(rc, 0, out)
        self.assertIn("ci pass", out)
        with open(self.log) as fh:
            calls = fh.read()
        self.assertIn("/actions/runs/300/jobs", calls)
        self.assertIn("/actions/runs/200/jobs", calls)

    def test_ap3_the_newest_run_wins_per_job_name(self):
        rc, out = self.runs([(300, [job("lint")]), (200, [job("lint", conclusion="failure"), job("scan")])])      # a rerun fixed lint
        self.assertEqual((rc, self.ci_txt()), (0, "pass"), out)
        rc, out = self.runs([(300, [job("lint", conclusion="failure")]), (200, [job("lint"), job("scan")])])      # a rerun broke lint
        self.assertEqual((rc, self.ci_txt()), (1, "fail"), out)

    def test_ap4_a_newest_job_not_finished_is_not_checked_even_when_an_old_run_passed(self):
        rc, out = self.runs([(300, [job("lint", status="in_progress", conclusion=None)]), (200, [job("lint")])])
        self.assertEqual((rc, out), (2, "QA 7 %s NOT_CHECKED ci" % self.head[:8]))

    def test_ap5_a_failed_jobs_call_for_any_run_is_not_checked(self):
        rc, out = self.runs([(300, [job("lint")]), (200, [job("scan")])], fail=(200,))
        self.assertEqual((rc, out), (2, "QA 7 %s NOT_CHECKED ci" % self.head[:8]))
        self.assertEqual(self.ci_txt(), "not_checked")

    def test_ap5b_a_failed_run_list_call_and_no_run_are_not_checked(self):
        rc, out = self.runs([(300, [job("lint")])], FAKE_GH_RUNS_FAIL="1")
        self.assertEqual((rc, self.ci_txt()), (2, "not_checked"), out)
        rc, out = self.runs([])
        self.assertEqual((rc, self.ci_txt()), (2, "not_checked"), out)

    def test_ap6_mac_mergify_and_skipped_stay_ignored_in_every_run(self):
        rc, out = self.runs([(300, [job("lint"), job("macOS shard 1", conclusion="failure")]), (200, [job("scan"), job("docs", conclusion="skipped"), job("Mergify Merge Protections", conclusion="failure")])])
        self.assertEqual((rc, self.ci_txt()), (0, "pass"), out)

    def test_ap7_ci_runs_json_lists_each_job_name_once_newest_first(self):
        self.runs([(300, [job("lint")]), (200, [job("lint", conclusion="failure"), job("scan")])])
        got = self.ci_json()
        self.assertEqual([(j["name"], j["conclusion"]) for j in got], [("lint", "success"), ("scan", "success")])


if __name__ == "__main__":
    unittest.main()
