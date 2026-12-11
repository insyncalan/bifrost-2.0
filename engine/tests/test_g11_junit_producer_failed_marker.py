"""Row 2323: tools/junit_producer_cron.py writes <runs>/facts/<ref>-<head8>/qa-failed when a run ends NOT CHECKED (no junit.xml, timeout, failed shallow clone), and `pick` skips a row with a marker younger than 6 hours so the next row is taken.
The load gate (rc 75) and the dry path write no marker. No network, no store, no gh: the dume and gate calls are fakes (helpers of test_g11_qa_junit_producer)."""
import datetime
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, H1, H2, H3, Args, Fake, row, writes_junit, q  # noqa: E402

NOW = datetime.datetime(2026, 12, 11, 12, 0, 0, tzinfo=datetime.timezone.utc)
FMT = "%Y-%m-%dT%H:%M:%SZ"


class Cloneless(Fake):
    """the first git step of the shallow clone fails."""
    def __call__(self, argv, timeout, env=None):
        if argv[0] == "git" and "init" in argv:
            self.calls.append((list(argv), timeout, env))
            return 1, ""
        return super().__call__(argv, timeout, env)


class PerHead(Fake):
    """the gate call answers per head: {head: rc or a callable(argv)}."""
    def __init__(self, runs, answers):
        super().__init__(runs)
        self.answers = answers

    def __call__(self, argv, timeout, env=None):
        if argv[0] == "bash" and "--head" in argv:
            self.calls.append((list(argv), timeout, env))
            a = self.answers[argv[argv.index("--head") + 1]]
            return (a(argv) if callable(a) else a), ""
        return super().__call__(argv, timeout, env)

    def qa_heads(self):
        return [c[0][c[0].index("--head") + 1] for c in self.calls if c[0][0] == "bash"]


class Marker(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        os.makedirs(os.path.join(self.mirror, q.MIRROR_REPO))
        self.out = []
        p = mock.patch.object(q, "utcnow", lambda: NOW)
        p.start()
        self.addCleanup(p.stop)

    def tick(self, rows, fake, apply=True):
        return q.tick(Args(self.runs, self.mirror, apply, {k: BODY for k in rows}), rows, self.out.append, fake)

    def fd(self, ref, head):
        return Path(self.runs) / "facts" / ("%s-%s" % (ref, head[:8]))

    def mark(self, ref, head, age_s, text=None):
        d = self.fd(ref, head)
        d.mkdir(parents=True, exist_ok=True)
        (d / "qa-failed").write_text(text if text is not None else "%s exit 2\n" % (NOW - datetime.timedelta(seconds=age_s)).strftime(FMT))

    def test_a_failed_run_writes_the_marker(self):
        rows = {"1": row(5, H1)}
        self.assertEqual(self.tick(rows, PerHead(self.runs, {H1: 2})), 2)
        self.assertIn("NOT CHECKED: ticket 1: no junit.xml (qa_run exit 2)", self.out)
        m = self.fd("5", H1) / "qa-failed"
        self.assertEqual(m.read_text(), "2026-12-11T12:00:00Z exit 2\n")
        self.assertEqual(len(m.read_text().splitlines()), 1)

    def test_the_next_tick_takes_the_next_row(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        self.mark("5", H1, 3600)
        fake = PerHead(self.runs, {H1: 2, H2: writes_junit(self.runs, "6", H2)})
        self.assertEqual(self.tick(rows, fake), 0, self.out)
        self.assertEqual(fake.qa_heads(), [H2])
        skips = [x for x in self.out if x.startswith("NOT CHECKED: ticket 1: qa_run failed at")]
        self.assertEqual(skips, ["NOT CHECKED: ticket 1: qa_run failed at 2026-12-11T11:00:00Z, retry after 2026-12-11T17:00:00Z"])
        self.assertTrue((self.fd("6", H2) / "junit.xml").is_file())

    def test_an_old_marker_is_retried(self):
        for age, runs in ((6 * 3600 - 60, []), (6 * 3600, [H1]), (7 * 3600, [H1])):
            with self.subTest(age=age):
                self.out.clear()
                self.mark("5", H1, age)
                fake = PerHead(self.runs, {H1: 2})
                self.tick({"1": row(5, H1)}, fake)
                self.assertEqual(fake.qa_heads(), runs)

    def test_a_new_head_is_not_skipped(self):
        self.mark("5", H1, 60)
        rows = {"1": row(5, H2)}
        fake = PerHead(self.runs, {H2: writes_junit(self.runs, "5", H2)})
        self.assertEqual(self.tick(rows, fake), 0, self.out)
        self.assertEqual(fake.qa_heads(), [H2])
        self.assertFalse([x for x in self.out if "qa_run failed at" in x])
        d = self.fd("5", H3)      # a row with a junit.xml is never skipped or retried: 0 candidates, even with a young marker
        d.mkdir(parents=True)
        (d / "junit.xml").write_text("<testsuite/>")
        self.mark("5", H3, 60)
        self.out.clear()
        fake = PerHead(self.runs, {})
        self.assertEqual(self.tick({"1": row(5, H3)}, fake), 0)
        self.assertEqual((fake.qa_heads(), self.out), ([], ["junit-producer-cron: nothing to run"]))

    def test_a_timeout_and_a_clone_failure_mark_but_the_load_gate_does_not(self):
        for rc, word in ((124, "timeout"), (137, "timeout")):
            with self.subTest(rc=rc):
                self.tick({"1": row(5, H1)}, PerHead(self.runs, {H1: rc}))
                self.assertEqual((self.fd("5", H1) / "qa-failed").read_text(), "2026-12-11T12:00:00Z exit %s\n" % word)
                (self.fd("5", H1) / "qa-failed").unlink()
        self.tick({"1": row(5, H2)}, Cloneless(self.runs))
        self.assertEqual((self.fd("5", H2) / "qa-failed").read_text(), "2026-12-11T12:00:00Z exit clone\n")
        self.tick({"1": row(5, H3)}, PerHead(self.runs, {H3: 75}))      # the load gate: the row did not fail, it did not start
        self.assertFalse((self.fd("5", H3) / "qa-failed").exists())
        self.tick({"1": row(7, "e" * 40)}, PerHead(self.runs, {}), apply=False)      # the dry path
        self.assertFalse(list(Path(self.runs).glob("facts/7-*")))

    def test_an_unreadable_marker_never_wedges_a_row(self):
        rows = {"1": row(5, H1), "2": row(6, H2), "3": row(7, H3)}
        self.mark("5", H1, 0, "")
        self.mark("6", H2, 0, "garbage\n")
        self.mark("7", H3, 0, "2026-12-11 11:59 exit 2\n")
        for t, ref, h in (("1", "5", H1), ("2", "6", H2), ("3", "7", H3)):
            self.out.clear()
            fake = PerHead(self.runs, {h: writes_junit(self.runs, ref, h)})
            self.assertEqual(self.tick({t: rows[t]}, fake), 0, self.out)
            self.assertEqual(fake.qa_heads(), [h])
            self.assertEqual([x for x in self.out if "marker unreadable" in x], ["NOT CHECKED: ticket %s: qa-failed marker unreadable, the row is tried again" % t])

    def test_every_row_marked_prints_nothing_to_run(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        self.mark("5", H1, 600)
        self.mark("6", H2, 1200)
        fake = PerHead(self.runs, {})
        self.assertEqual(self.tick(rows, fake), 0)
        self.assertEqual(fake.qa_heads(), [])
        self.assertEqual(len([x for x in self.out if "qa_run failed at" in x]), 2)
        self.assertEqual(self.out[-1], "junit-producer-cron: nothing to run")

    def test_the_marker_is_written_whole_and_replaced(self):
        rows = {"1": row(5, H1)}
        self.tick(rows, PerHead(self.runs, {H1: 2}))
        with mock.patch.object(q, "utcnow", lambda: NOW + datetime.timedelta(hours=7)):
            self.tick(rows, PerHead(self.runs, {H1: 3}))
        files = sorted(p.name for p in self.fd("5", H1).iterdir())
        self.assertEqual(files, ["qa-failed"])
        self.assertEqual((self.fd("5", H1) / "qa-failed").read_text(), "2026-12-11T19:00:00Z exit 3\n")


if __name__ == "__main__":
    unittest.main()
