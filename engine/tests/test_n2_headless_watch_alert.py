"""N2 (tick 45): the alerting slice of tools/headless_watch.py: one note per flagged job per Dubai day, dry by default, --crontab rule, never fails open.
Nothing real: tmp dirs, an injected sender and clock."""
import contextlib
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_defect_2216 import NOW, Base, job_entry, run_line, hw, stamp  # noqa: E402


class Alert(Base):
    def setUp(self):
        super().setUp()
        self.state = os.path.join(self.root, "state.json")
        self.sent = []

    def dry_job(self, name, mins=120):
        self.log(name, [run_line(name, mins + 5, "dry"), run_line(name, mins, "dry")])
        self.waiting(name, 1)

    def clean_job(self, name):
        self.log(name, [run_line(name, 10)])
        self.waiting(name, 0)

    def send(self, man, ok=True, extra=("--send", "--state"), now=NOW, cron=None):
        argv = ["--manifest", man, "--logs", self.logs] + list(extra)
        if "--state" in argv:
            argv.append(self.state)
        if cron is not None:
            p = os.path.join(self.root, "cron.txt")
            open(p, "w").write(cron)
            argv += ["--crontab", p]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hw.main(argv, now=now, sender=lambda to, text, key: self.sent.append((to, text, key)) or ok)
        return rc, out.getvalue()

    def test_dry_61_minutes_with_work_raises_exactly_one_send(self):
        self.dry_job("a", 61)
        man = self.manifest({"jobs": [job_entry("a")]})
        rc, out = self.send(man)
        self.assertEqual((rc, len(self.sent)), (1, 1))
        self.assertIn("job a", self.sent[0][1])
        self.assertEqual(self.sent[0][0], "jarvis,wanda")
        self.assertIn("sent=1", out)
        self.send(man)                                   # the same day: no second note
        self.assertEqual(len(self.sent), 1)

    def test_a_clean_live_log_raises_none(self):
        self.clean_job("a")
        rc, out = self.send(self.manifest({"jobs": [job_entry("a")]}))
        self.assertEqual((rc, self.sent), (0, []))

    def test_next_dubai_day_sends_again(self):
        self.dry_job("a", 61)
        man = self.manifest({"jobs": [job_entry("a")]})
        self.send(man)
        import datetime
        later = NOW + datetime.timedelta(days=1)
        self.log("a", [run_line("a", 1, "dry")])        # still dry (the old ts is far older: keeps the streak start)
        self.log("a", [(later - datetime.timedelta(minutes=200)).strftime('{"ts": "%Y-%m-%d %H:%M", "job": "a", "mode": "dry", "rc": 0}')], age_min=-1440 + 1)
        self.send(man, now=later)
        self.assertEqual(len(self.sent), 2)

    def test_eight_flagged_jobs_one_note_each(self):
        names = ["j%d" % i for i in range(8)]
        for n in names:
            self.dry_job(n)
        rc, _ = self.send(self.manifest({"jobs": [job_entry(n) for n in names]}))
        self.assertEqual((rc, len({k for _, _, k in self.sent})), (1, 8))

    def test_without_send_nothing_is_sent_and_state_is_not_written(self):
        self.dry_job("a")
        rc, out = self.send(self.manifest({"jobs": [job_entry("a")]}), extra=())
        self.assertEqual((rc, self.sent), (1, []))
        self.assertIn("would send to jarvis,wanda", out)
        self.assertFalse(os.path.exists(self.state))

    def test_failed_send_is_not_checked_and_retried_next_run(self):
        self.dry_job("a")
        man = self.manifest({"jobs": [job_entry("a")]})
        rc, out = self.send(man, ok=False)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: the note for job a was not sent", out)
        self.assertFalse(os.path.exists(self.state))
        self.send(man)
        self.assertEqual(len(self.sent), 2)

    def test_bad_state_file_sends_nothing(self):
        self.dry_job("a")
        open(self.state, "w").write("[1]")
        rc, out = self.send(self.manifest({"jobs": [job_entry("a")]}))
        self.assertEqual((rc, self.sent), (2, []))

    def test_send_needs_state_and_a_json_list_cmd(self):
        self.dry_job("a")
        man = self.manifest({"jobs": [job_entry("a")]})
        for extra in (["--send"], ["--send", "--state", self.state], ["--send", "--state", self.state, "--send-cmd", "echo hi"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = hw.main(["--manifest", man, "--logs", self.logs] + extra, now=NOW)
            self.assertEqual(rc, 2, extra)
            self.assertIn("REFUSED", out.getvalue())

    def test_crontab_missing_or_commented_line_is_flagged(self):
        self.clean_job("a")
        man = self.manifest({"jobs": [job_entry("a")]})
        self.assertEqual(self.send(man, cron="*/5 * * * * run a\n")[0], 0)
        rc, out = self.send(man, cron="# */5 * * * * run a\n")
        self.assertEqual(rc, 1)
        self.assertIn("no active cron line", out)
        self.assertEqual(len(self.sent), 1)

    def test_a_job_name_inside_a_longer_word_does_not_count_as_a_cron_line(self):      # Hawkeye+Cap CHANGES 15:19Z: the name is a whole token, never a substring
        self.clean_job("a")
        man = self.manifest({"jobs": [job_entry("a")]})
        for cron in ("*/5 * * * * /usr/bin/backup-all\n", "*/5 * * * * /usr/bin/a-b\n", "*/5 * * * * run a_b\n", "*/5 * * * * run xa\n", "*/5 * * * * run 1a\n"):
            rc, out = self.send(man, cron=cron)
            self.assertEqual(rc, 1, cron)
            self.assertIn("no active cron line", out, cron)
        self.assertEqual(len(self.sent), 1)      # one note per flagged job per Dubai day: the first flag sent it, the next runs the same day send none

    def test_a_job_name_as_a_whole_token_is_a_cron_line(self):
        self.clean_job("a")
        man = self.manifest({"jobs": [job_entry("a")]})
        for cron in ("*/5 * * * * run a\n", "*/5 * * * * run a", "*/5 * * * * /opt/bin/a --x\n", "*/5 * * * * run --job=a\n", "*/5 * * * * run 'a'\n", "# c\n*/5 * * * * run a\n"):
            rc, out = self.send(man, cron=cron)
            self.assertEqual(rc, 0, cron)
            self.assertNotIn("no active cron line", out, cron)

    def test_unreadable_crontab_is_not_checked(self):
        self.clean_job("a")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hw.main(["--manifest", self.manifest({"jobs": [job_entry("a")]}), "--logs", self.logs, "--crontab", os.path.join(self.root, "none")], now=NOW)
        self.assertEqual(rc, 2)

    def test_not_checked_job_is_never_sent_as_a_flag(self):
        self.log("a", ["not json"])
        self.waiting("a", 1)
        rc, out = self.send(self.manifest({"jobs": [job_entry("a")]}))
        self.assertEqual((rc, self.sent), (2, []))


if __name__ == "__main__":
    unittest.main()
