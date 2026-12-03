"""Row 2009 (G11 NEW-N6a): tools/pickup_queue.py --plan-write FILE writes the pickup plan file {entries, shortfall} that pickup_tick_run --plan reads.
The KV reader and the clock are injected fakes: no live KV, no GitHub, no wo.py, no crontab, no real clock, no sender. No test is skipped."""
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pickup_queue  # noqa: E402
import pickup_queue_run as pqr  # noqa: E402
import pickup_tick_run  # noqa: E402
from bifrost import pickup, pickup_path  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=DUBAI)
L1, L2, L3 = pickup_path.BUILD_LEADS
NOT_READ = "not checked: the Build count of this lead was not read"


def slurp(path, mode="rb"):
    with open(path, mode) as f:
        return f.read()


def spit(path, data):
    with open(path, "wb") as f:
        f.write(data)


def build_rows(lead, n, start=100, **extra):
    return {str(start + i): dict({"stage": 2, "stage_numbering": 2, "owner": lead}, **extra) for i in range(n)}


def reader_of(rows, notes=()):
    return lambda: (rows, list(notes))


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.plan = os.path.join(self.dir, "plan.json")
        self.lines = []

    def run_main(self, argv, rows=None, reader=None):
        return pickup_queue.main(argv, reader=reader or reader_of(rows), now=NOW, out=self.lines.append)

    def files(self):
        return sorted(os.listdir(self.dir))


class Counts(unittest.TestCase):
    def test_counts_per_lead_from_build_rows_only(self):
        rows = {}
        rows.update(build_rows(L1, 4, 100))
        rows.update(build_rows(L2, 2, 200))
        rows["300"] = {"stage": 1, "stage_numbering": 2, "owner": L1}      # Ready, not Build
        rows["301"] = {"stage": 3, "stage_numbering": 2, "owner": L1, "sub_state": "qa"}      # QA
        rows["302"] = {"stage": 2, "stage_numbering": 2, "owner": "Nobody"}      # owner outside BUILD_LEADS
        rows["303"] = {"stage": 2, "stage_numbering": 2}      # no owner
        rows["304"] = {"stage": 2, "stage_numbering": 2, "builder": L3}      # the other field
        rows["x5"] = {"stage": 2, "stage_numbering": 2, "owner": L1}      # key not a ticket number
        rows["306"] = "not a dict"
        rows["307"] = {"stage": 9, "owner": L1}      # outside the stage rules
        self.assertEqual(pickup_queue.LEAD_FIELD, "owner")
        self.assertEqual(pickup_queue.lead_counts(rows), {L1: 4, L2: 2, L3: 0})
        self.assertEqual(pickup_queue.lead_counts(rows, leads=(L3,), field="builder"), {L3: 1})
        self.assertEqual(pickup_queue.lead_counts({}), {L1: 0, L2: 0, L3: 0})
        self.assertIs(pickup_queue.BUILD_LEADS, pickup_path.BUILD_LEADS)


class Plan(unittest.TestCase):
    def test_each_lead_below_ten_has_one_shortfall_row_and_all_at_ten_has_none(self):
        p = pickup_queue.plan_of({L1: 4, L2: 10, L3: 12}, 3)
        self.assertEqual(p, {"entries": [], "shortfall": [[L1, 4, 6, "3 Ready ticket(s) wait for pickup"]]})
        p = pickup_queue.plan_of({L1: 0, L2: 9, L3: 1}, 0)
        self.assertEqual(p["shortfall"], [[L1, 0, 10, "the queue is empty"], [L2, 9, 1, "the queue is empty"], [L3, 1, 9, "the queue is empty"]])
        self.assertEqual(pickup_queue.plan_of({L1: 10, L2: 10, L3: 10}, 5), {"entries": [], "shortfall": []})
        self.assertEqual(pickup_queue.plan_of({L1: 10, L2: 10, L3: 10}, 0), {"entries": [], "shortfall": []})
        for lead, have, short, _ in pickup_queue.plan_of({L1: 3, L2: 3, L3: 3}, 1)["shortfall"]:
            self.assertEqual(short, pickup_path.shortfall(have))

    def test_unread_count_is_not_checked_never_a_shortfall_of_ten(self):
        p = pickup_queue.plan_of({L1: None, L3: 10}, 2)      # L1 unread, L2 missing, L3 at ten
        self.assertEqual(p["shortfall"], [[L1, None, None, NOT_READ], [L2, None, None, NOT_READ]])
        self.assertEqual(pickup.digest_lines(json.loads(json.dumps(p))), ["%s: %s" % (L1, NOT_READ), "%s: %s" % (L2, NOT_READ)])
        p = pickup_queue.plan_of({L1: True, L2: -1, L3: "7"}, 0)
        self.assertEqual([r[1:3] for r in p["shortfall"]], [[None, None]] * 3)


class Tool(Base):
    def test_plan_write_writes_one_atomic_file_and_old_output_is_unchanged(self):
        rows = dict(build_rows(L1, 4), **{"10": {"stage": 1, "stage_numbering": 2}, "20": {"stage": 1, "stage_numbering": 2}})
        queue = os.path.join(self.dir, "queue.json")
        self.assertEqual(self.run_main(["--write", queue], rows), 0)
        old_out, old_files = list(self.lines), self.files()
        self.assertEqual(len(old_out), 4)
        self.assertEqual(old_files, ["queue.json"])
        self.lines.clear()
        os.unlink(queue)
        self.assertEqual(self.run_main([], rows), 0)
        dry_out = list(self.lines)
        self.assertEqual((len(dry_out), self.files()), (4, []))
        self.lines.clear()
        order, real_fsync, real_replace = [], os.fsync, os.replace

        def fs(fd):
            order.append("fsync")
            return real_fsync(fd)

        def rep(a, b):
            order.append("replace")
            self.assertTrue(os.path.exists(a) and os.path.dirname(a) == self.dir and a != b)
            return real_replace(a, b)
        with mock.patch.object(os, "fsync", fs), mock.patch.object(os, "replace", rep):
            self.assertEqual(self.run_main(["--plan-write", self.plan], rows), 0)
        self.assertEqual(order, ["fsync", "replace"])
        self.assertEqual(self.files(), ["plan.json"])
        raw = slurp(self.plan, "r")
        self.assertEqual(raw.count("\n"), 1)
        self.assertTrue(raw.endswith("\n"))
        self.assertEqual(json.loads(raw), {"entries": [], "shortfall": [
            [L1, 4, 6, "2 Ready ticket(s) wait for pickup"], [L2, 0, 10, "2 Ready ticket(s) wait for pickup"], [L3, 0, 10, "2 Ready ticket(s) wait for pickup"]]})
        self.assertEqual(self.lines[:4], dry_out)      # the four lines, byte for byte
        self.assertEqual(self.lines[4], "pickup-plan 2026-12-03 12:00 mode=write leads=3 short=3 written=%s" % self.plan)
        self.assertEqual(len(self.lines), 5)
        # with --write too: the four lines are as before, the plan line follows
        self.lines.clear()
        self.assertEqual(self.run_main(["--write", queue, "--plan-write", self.plan], rows), 0)
        self.assertEqual(self.lines[:4], old_out)
        self.assertTrue(self.lines[4].startswith("pickup-plan "))
        self.assertEqual(self.files(), ["plan.json", "queue.json"])
        # three bad targets: a link, a FIFO, a folder
        real, link, fifo, folder = (os.path.join(self.dir, n) for n in ("real.json", "link.json", "fifo.json", "folder.json"))
        spit(real, b"keep")
        os.symlink(real, link)
        os.mkfifo(fifo)
        os.mkdir(folder)
        for bad in (link, fifo, folder):
            self.lines.clear()
            self.assertEqual(self.run_main(["--plan-write", bad], rows), 2)
            self.assertEqual(len(self.lines), 1)
            self.assertRegex(self.lines[0], r"^NOT CHECKED: pickup_queue did not run \(target %s not usable: \w+\)$" % re.escape(bad))
        self.assertEqual(slurp(real), b"keep")
        self.assertTrue(os.path.islink(link) and os.path.isdir(folder))

    def test_plan_is_written_when_no_row_is_ready(self):
        queue = os.path.join(self.dir, "queue.json")
        spit(queue, b'["999"]')
        rows = build_rows(L2, 3)
        self.assertEqual(self.run_main(["--write", queue, "--plan-write", self.plan], rows), 2)
        self.assertEqual(json.loads(slurp(self.plan))["shortfall"][1], [L2, 3, 7, "the queue is empty"])
        self.assertIn("NOT CHECKED: pickup_queue did not run (no ready row in the KV)", self.lines)
        self.assertEqual(slurp(queue), b'["999"]')
        self.assertEqual(self.files(), ["plan.json", "queue.json"])
        self.assertFalse([ln for ln in self.lines if ln.startswith("pickup-queue ")])

    def test_failed_key_writes_no_plan_and_leaves_the_old_file(self):
        spit(self.plan, b"old plan")
        note = "NOT CHECKED: key 77 could not be read"
        rows = dict(build_rows(L1, 2), **{"10": {"stage": 1, "stage_numbering": 2}})
        self.assertEqual(self.run_main(["--plan-write", self.plan], reader=reader_of(rows, [note])), 2)
        self.assertEqual(slurp(self.plan), b"old plan")
        self.assertIn(note, self.lines)
        self.assertFalse([ln for ln in self.lines if ln.startswith("pickup-plan ")])
        self.assertEqual(self.files(), ["plan.json"])
        self.lines.clear()
        os.unlink(self.plan)
        self.assertEqual(self.run_main(["--plan-write", self.plan], reader=reader_of({}, [note])), 2)      # all failed, nothing ready
        self.assertEqual(self.files(), [])

    def test_written_plan_is_read_by_pickup_tick_run_and_gives_the_digest_lines(self):
        rows = dict(build_rows(L1, 4), **{"10": {"stage": 1, "stage_numbering": 2}})
        self.assertEqual(self.run_main(["--plan-write", self.plan], rows), 0)
        plan = pickup_tick_run.read_plan(self.plan)
        self.assertEqual(pickup.digest_lines(plan), [
            "%s: 4 of 10 in Build, short by 6 (1 Ready ticket(s) wait for pickup)" % L1,
            "%s: 0 of 10 in Build, short by 10 (1 Ready ticket(s) wait for pickup)" % L2,
            "%s: 0 of 10 in Build, short by 10 (1 Ready ticket(s) wait for pickup)" % L3])
        rows = {}
        for i, lead in enumerate(pickup_path.BUILD_LEADS):
            rows.update(build_rows(lead, 10, 100 + 100 * i))
        rows["10"] = {"stage": 1, "stage_numbering": 2}
        self.assertEqual(self.run_main(["--plan-write", self.plan], rows), 0)
        plan = pickup_tick_run.read_plan(self.plan)
        self.assertEqual((plan, pickup.digest_lines(plan)), ({"entries": [], "shortfall": []}, []))


class Hostile(Base):
    def test_odd_owner_values_count_for_nobody_and_a_raising_reader_is_not_checked(self):
        odd = [[L1], {"a": L1}, 7, 1.5, True, None, "x" * (70 * 1024 * 1024), L1 + "\x00", L1 + " ", L1.lower(), b"\xff".decode("latin-1")]
        nest = "[" * 5000 + "]" * 5000
        rows = {str(100 + i): {"stage": 2, "stage_numbering": 2, "owner": v} for i, v in enumerate(odd)}
        rows["500"] = {"stage": 2, "stage_numbering": 2, "owner": nest}
        rows["٥"] = {"stage": 2, "stage_numbering": 2, "owner": L1}      # a non-ASCII digit key
        rows["1e3"] = {"stage": 2, "stage_numbering": 2, "owner": L1}
        rows[7] = {"stage": 2, "stage_numbering": 2, "owner": L1}
        self.assertEqual(pickup_queue.lead_counts(rows), {L1: 0, L2: 0, L3: 0})
        self.assertEqual(self.run_main(["--plan-write", self.plan], rows), 2)      # no ready row, plan still written
        self.assertEqual(json.loads(slurp(self.plan))["shortfall"][0][:3], [L1, 0, 10])

        def boom(exc):
            def r():
                raise exc
            return r
        for exc in (OSError("down"), RecursionError(), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad"), ValueError("x")):
            self.lines.clear()
            spit(self.plan, b"old")
            self.assertEqual(self.run_main(["--plan-write", self.plan], reader=boom(exc)), 2)
            self.assertEqual(self.lines, ["NOT CHECKED: pickup_queue did not run (KV not read: %s)" % type(exc).__name__])
            self.assertEqual(slurp(self.plan), b"old")
        for exc in (KeyboardInterrupt(), SystemExit(3)):
            with self.assertRaises(type(exc)):
                self.run_main(["--plan-write", self.plan], reader=boom(exc))
        # the plan line goes through safe_line (a control character in the path is not printed raw)
        weird = os.path.join(self.dir, "pl\x1bn.json")
        self.lines.clear()
        self.assertEqual(self.run_main(["--plan-write", weird], {"1": {"stage": 1, "stage_numbering": 2}}), 0)
        self.assertFalse(any("\x1b" in ln for ln in self.lines))


class Wrapper(unittest.TestCase):
    def test_plan_write_flag_only_while_the_switch_file_exists(self):
        calls = []

        def fake(argv, timeout):
            calls.append(argv)
            return 0, '["a"]\npickup-queue 2026-12-03 10:00 mode=dry ready=1 listed=1 written=no'
        clock = lambda: datetime.datetime(2026, 12, 3, 10, 0)  # noqa: E731
        with tempfile.TemporaryDirectory() as d:
            def go(*extra):
                calls.clear()
                pqr.main(["--state-dir", d, "--checkout", d] + list(extra), run=fake, clock=clock, out=lambda _l: None)
                return list(calls[0])
            argv = go()
            self.assertNotIn("--plan-write", argv)
            self.assertNotIn("--write", argv)
            spit(os.path.join(d, "pickup-queue.write"), b"x")
            argv = go()
            self.assertEqual(argv.count("--plan-write"), 1)
            self.assertEqual(argv[argv.index("--plan-write") + 1], os.path.join(os.path.abspath(d), "pickup-plan.json"))
            self.assertEqual(argv.count("--write"), 1)
            argv = go("--plan-file", "p.json", "--queue-file", "q.json")
            self.assertEqual(argv[argv.index("--plan-write") + 1], os.path.abspath("p.json"))
            self.assertEqual(argv[-2:], ["--write", os.path.abspath("q.json")])
            self.assertEqual(sum(1 for a in argv if a.endswith(".py")), 1)
            os.unlink(os.path.join(d, "pickup-queue.write"))
            self.assertNotIn("--plan-write", go("--plan-file", "p.json"))
            self.assertEqual(sorted(os.listdir(d)), ["pickup-queue.lock"])      # the wrapper made no plan file and no switch
            # the cron line never carries the flag, nor the switch name
            cron = []
            pqr.main(["--print-cron", "--state-dir", d, "--checkout", d, "--plan-file", "p.json"], out=cron.append)
            self.assertEqual(len(cron), 2)
            for ln in cron:
                self.assertNotIn("--plan-write", ln)
                self.assertNotIn("pickup-queue.write", ln)
        doc = slurp(os.path.join(ROOT, "docs", "pickup-tick-install.md"), "r")
        m = re.search(r"^## The queue run \(row NEW-N5\)\n(.*?)(?=^## |\Z)", doc, re.S | re.M)
        self.assertTrue(m)
        for word in ("--plan-write", "pickup-plan.json", "--plan-file", "--plan FILE --digest-deadline TEXT", "pickup_tick_run"):
            self.assertIn(word, m.group(1))


class Dry(unittest.TestCase):
    PINNED = {"engine/bifrost/pickup_path.py": "dcb956f05e4b340c446036a61dc8c60855fb1dcfed0d0833df00f61c11cc70d7",
              "engine/bifrost/pickup.py": "5259348cebca9cd67622f9e16d052a7d10310fcd2481b11ac718cf4e2443ff83",
              "tools/pickup_tick_run.py": "a67cde7877fcf103bed777380dd308fa859fe507cc882e2968c12efbdb990a32"}

    def test_nothing_is_sent_and_the_three_files_are_unchanged(self):
        code = re.sub(r'""".*?"""', "", slurp(os.path.join(ROOT, "tools", "pickup_queue.py"), "r"), flags=re.S)
        for bad in ("notifier", "digest_send", "send_digest", "sender", "subprocess", "import socket", "dume_client", "wo.py"):
            self.assertNotIn(bad, code, bad)
        self.assertIn("from bifrost import", code)
        self.assertNotRegex(code, r"\b10\b")      # no second copy of the target number
        for lead in pickup_path.BUILD_LEADS:
            self.assertNotIn(lead, code)      # no second copy of the lead names
        self.assertEqual(pickup_queue.PER_LEAD_BUILD_TARGET, pickup_path.PER_LEAD_BUILD_TARGET)
        # pickup_path.py, pickup.py, pickup_tick_run.py are byte for byte main at the time of this row: pinned sha256, no git call (CI has no base ref)
        for rel, want in self.PINNED.items():
            self.assertEqual(hashlib.sha256(slurp(os.path.join(ROOT, rel))).hexdigest(), want, rel)


if __name__ == "__main__":
    unittest.main()
