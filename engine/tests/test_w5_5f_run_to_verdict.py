"""W5-5f: a REAL run folder of tools/qa_server/qa_run.sh (--repo/--head/--base on a fixture repo, no network, no gh) goes through qa_glue (read_run, server_line) into
tools/qa_submit.py on a temp ledger, and the ledger gives (or does not give) the verdict event.
What the chain does today (read from the code, pinned here):
 - the folder is facts/<ref>-<head8>/ with verdict.txt and test_honesty.json; the ref is `local` for the --repo form, so qa_glue's `ticket` argument must be that ref.
 - qa_run.sh does NOT produce scope or ci for a local run (printed as NOT RUN); qa_submit needs scope and ci pass for QA_PASSED, so those two lines are supplied by hand here.
 - a test_honesty failure reaches the ledger only through read_run (test_honesty line fail); server_line gives None for it (it covers tests:<module> and npm_ci only).
 - a NOT_CHECKED run gives a `not checked` test_honesty line: no pass event, no fail event.
Every test is a regression pin of code that already works, not red-first."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import qa_submit as q  # noqa: E402
from bifrost import db, ledger, qa_glue  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
HONESTY = os.path.join(REPO, "tools", "honesty_check.py")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
TWO = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 2)\n"
THREE = TWO + "\n    def test_three(self):\n        self.assertEqual(3, 3)\n"
ONE = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"
FAILING = TWO.replace("assertEqual(2, 2)", "assertEqual(2, 3)")
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
TICKET = "local"                                                 # the ref qa_run.sh writes into the folder name and the verdict line for the --repo form


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class RunToVerdict(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.gate = os.path.join(self.tmp, "gate.sh")
        with open(self.gate, "w") as fh:
            fh.write('#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')   # stands in for loadgate.sh: no load wait
        self.con = None

    def fixture(self, name, base_files, head_files):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        git(repo, "init", "-q")
        shas = []
        for files, msg in ((base_files, "base"), (head_files, "head")):
            for rel, text in files.items():
                path = os.path.join(repo, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write(text)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", msg)
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def qa_run(self, name, base_files, head_files):
        """Runs qa_run.sh for real; -> (exit code, verdict line, run folder, head sha)."""
        repo, base, head = self.fixture(name, base_files, head_files)
        runs = os.path.join(self.tmp, "runs-" + name)
        env = dict(os.environ, QA_RUNS=runs, QA_LOADGATE=self.gate, HONESTY=HONESTY)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        folder = os.path.join(runs, "facts", "%s-%s" % (TICKET, head[:8]))
        self.assertTrue(os.path.isdir(folder), (r.stdout, r.stderr))
        return r.returncode, r.stdout.strip(), folder, head

    def ledger(self, head):
        path = os.path.join(self.tmp, "ledger.db")
        con = db.migrate(db.connect(path))
        for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"},
                               {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": head}), 1):
            env = {"ticket": TICKET, "source": "gh", "source_id": "s%d" % i, "event": e, "actor": "dume", "role": "Dum-E", "ts": i}
            self.assertEqual(ledger.submit(con, env)["status"], "accepted")
        self.con = con
        return path

    def order(self, folder, head, extra=()):
        """qa_glue builds the test_honesty line (and the server line) of the run folder; `extra` are the lines the QA Server does not write for a local run."""
        run_id, at = qa_glue.run_stamp(folder)
        lines = [qa_glue.read_run(folder, TICKET, head, run_id, at)]
        srv = qa_glue.server_line(folder, TICKET, head, run_id, at)
        return lines, srv, [dict(check=c, head=head, result="pass", run_id=run_id, finished_at=at) for c in extra]

    def submit(self, path, lines):
        out = q.run(path, {"ticket": TICKET, "need": NEED, "lines": lines}, apply=True, now=2000)
        events = [(r[0], r[1]) for r in self.con.execute("SELECT kind, head FROM event_log WHERE ticket = ? AND kind IN ('QA_PASSED', 'QA_FAILED') ORDER BY seq", (TICKET,)).fetchall()]
        return out, events

    def test_passing_run_folder_gives_qa_passed_on_its_head(self):
        rc, line, folder, head = self.qa_run("ok", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        self.assertEqual(rc, 0, line)
        for f in ("verdict.txt", "test_honesty.json"):
            self.assertTrue(os.path.isfile(os.path.join(folder, f)), f)
        lines, srv, extra = self.order(folder, head, ("scope", "ci"))
        self.assertEqual((lines[0]["check"], lines[0]["result"], lines[0]["head"]), ("test_honesty", "pass", head))
        self.assertEqual((srv["check"], srv["result"], srv["head"]), ("server", "pass", head))
        path = self.ledger(head)
        out, events = self.submit(path, lines + extra)
        self.assertEqual((out["verdict"], out["refused"], out["submitted"]), ("QA_PASSED", [], 3))
        self.assertEqual(events, [("QA_PASSED", head)])
        # a second submit of the same order is no second event
        out, events = self.submit(path, lines + extra)
        self.assertEqual((out["duplicates"], events), (3, [("QA_PASSED", head)]))

    def test_the_server_line_is_not_a_ledger_check_so_the_pass_cannot_come_from_it_alone(self):
        rc, line, folder, head = self.qa_run("alone", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        lines, srv, _ = self.order(folder, head)
        self.assertIsNotNone(srv)
        out, events = self.submit(self.ledger(head), lines + [srv])
        self.assertIsNone(out["verdict"])                        # scope and ci are owed: qa_run.sh does not run them for a local run (LIMIT)
        self.assertEqual(events, [])

    def test_deleted_test_run_folder_gives_qa_failed(self):
        rc, line, folder, head = self.qa_run("del", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": ONE})
        self.assertEqual((rc, line), (1, "QA local %s QA_FAILED test_honesty" % head[:8]))
        lines, srv, extra = self.order(folder, head, ("scope", "ci"))
        self.assertEqual(lines[0]["result"], "fail")
        self.assertIsNone(srv)                                   # server_line covers tests:<module> and npm_ci only; test_honesty goes through read_run
        out, events = self.submit(self.ledger(head), lines + extra)
        self.assertEqual(out["verdict"], "QA_FAILED")
        self.assertEqual(events, [("QA_FAILED", head)])

    def test_deleted_test_alone_is_enough_for_qa_failed(self):
        rc, line, folder, head = self.qa_run("delalone", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": ONE})
        lines, _, _ = self.order(folder, head)
        out, events = self.submit(self.ledger(head), lines)
        self.assertEqual((out["verdict"], events), ("QA_FAILED", [("QA_FAILED", head)]))

    def test_failing_test_module_gives_a_server_fail_line_and_the_engine_event(self):
        rc, line, folder, head = self.qa_run("failmod", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": FAILING})
        self.assertEqual(line, "QA local %s QA_FAILED tests:test_a" % head[:8])
        lines, srv, _ = self.order(folder, head)
        self.assertEqual(lines[0]["result"], "not checked")      # verdict exit 1 but the honesty output says ok: read_run treats the disagreement as not checked (conservative)
        self.assertEqual(srv["result"], "fail")
        self.assertEqual(qa_glue.verdict_event(NEED, lines + [srv], head, TICKET), {"type": "QA_FAILED", "ticket": TICKET, "head_sha": head})
        # LIMIT: qa_submit cannot take the server line (it is no result of a ledger check): the failing module reaches the ledger only through verdict_event
        out, events = self.submit(self.ledger(head), lines)
        self.assertEqual((out["verdict"], events), (None, []))

    def test_not_checked_run_gives_no_pass_and_no_fail_event(self):
        stub = "import sys\nsys.exit(3)\n"                       # a pre_ci.py at the base that exits 3: NOT_CHECKED pre_ci
        rc, line, folder, head = self.qa_run("nc", {"engine/tests/test_a.py": TWO, "tools/pre_ci.py": stub}, {"engine/tests/test_a.py": THREE})
        self.assertEqual((rc, line), (2, "QA local %s NOT_CHECKED pre_ci" % head[:8]))
        lines, srv, extra = self.order(folder, head, ("scope", "ci"))
        self.assertEqual(lines[0]["result"], "not checked")      # exit code 2 of the verdict: read_run keeps nothing of the script output
        self.assertIsNone(srv)
        out, events = self.submit(self.ledger(head), lines + extra)
        self.assertEqual((out["verdict"], out["refused"], events), (None, [], []))
        self.assertEqual(self.con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (TICKET,)).fetchone()[0], 3)

    def test_a_folder_of_another_head_gives_no_line(self):
        rc, line, folder, head = self.qa_run("other", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        run_id, at = qa_glue.run_stamp(folder)
        self.assertEqual(qa_glue.read_run(folder, TICKET, "f" * 40, run_id, at)["result"], "not checked")
        self.assertIsNone(qa_glue.server_line(folder, TICKET, "f" * 40, run_id, at))

    def test_a_bad_finished_at_string_is_still_refused_not_turned_into_a_time(self):
        rc, line, folder, head = self.qa_run("badat", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE})
        lines, _, extra = self.order(folder, head, ("scope", "ci"))
        lines[0]["finished_at"] = "yesterday"
        out, events = self.submit(self.ledger(head), lines + extra)
        self.assertEqual(len(out["refused"]), 1)
        self.assertEqual((out["verdict"], events), (None, []))


if __name__ == "__main__":
    unittest.main()
