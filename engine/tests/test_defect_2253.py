"""Row 2253: tools/pr_merged_cron.sh runs ONE merged_gh_state step between the linker and the mover (own flag file apply-gstate), and
tools/merged_gh_state.py bounds its Dum-E reads per run (N rows, T seconds; rows over the cap are NOT CHECKED with the word cap, rc 2,
picked up by a later run). Stub tools in a tmp dir for the wrapper; a fake bucket and a stub reader for the cap. No live Dum-E, no live KV."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import feed_of, rec  # noqa: E402
from tests.test_defect_2249 import Base, WRAPPER  # noqa: E402
import merged_gh_state as mg  # noqa: E402
import merged_to_5 as m5  # noqa: E402

RUNS = [["Bifrost CI", "success", 1], ["Scan", "success", 2]]


class Order(Base):
    def setUp(self):
        super().setUp()
        # one call file for all three steps, to see the order
        for n, tag in (("gstate_stub.py", "gstate"),):
            self.gstate = self.stub(n, tag)

    def test_the_wrapper_runs_the_gh_state_step_between_linker_and_mover(self):
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.got(), ["link --prs %s" % self.list, "gstate --kv --prs %s" % self.list, "move --kv --prs %s" % self.list])
        self.assertEqual(sum(1 for t in self.got() if t.startswith("gstate")), 1)
        with open(WRAPPER) as fh:
            src = fh.read()
        self.assertLess(src.index('"$TOOL" --prs'), src.index('"$GSTATE" --kv'))
        self.assertLess(src.index('"$GSTATE" --kv'), src.index('"$MOVER" --kv'))

    def test_the_three_flags_are_independent(self):
        flags = {"link": self.flagl, "gstate": os.path.join(self.pd, "apply-gstate"), "move": self.flagm}
        for on in ("link", "gstate", "move"):
            if os.path.exists(self.calls):
                os.remove(self.calls)
            for f in flags.values():
                if os.path.lexists(f):
                    os.remove(f)
            with open(flags[on], "w") as fh:
                fh.write("live\n")
            rc, o, e = self.run_wrapper()
            self.assertEqual(rc, 0, o + e)
            applied = sorted(l.split()[0] for l in self.got() if "--apply" in l)
            self.assertEqual(applied, [on], (on, self.got()))


class Modes(Base):
    def setUp(self):
        super().setUp()
        self.gstate = self.stub("gstate_stub.py", "gstate")
        self.fg = os.path.join(self.pd, "apply-gstate")

    def test_dry_and_apply_reach_the_gh_state_step(self):
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual([l for l in self.got() if l.startswith("gstate")], ["gstate --kv --prs %s" % self.list])
        os.remove(self.calls)
        with open(self.fg, "w") as fh:
            fh.write("live\n")
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual([l for l in self.got() if l.startswith("gstate")], ["gstate --kv --prs %s --apply" % self.list])
        # empty file, symlink, folder: dry
        for kind in ("empty", "symlink", "dir"):
            os.remove(self.fg) if os.path.lexists(self.fg) and not os.path.isdir(self.fg) else None
            if os.path.isdir(self.fg):
                os.rmdir(self.fg)
            if kind == "empty":
                open(self.fg, "w").close()
            elif kind == "symlink":
                real = os.path.join(self.d, "real")
                with open(real, "w") as fh:
                    fh.write("live\n")
                os.symlink(real, self.fg)
            else:
                os.mkdir(self.fg)
            os.remove(self.calls)
            self.run_wrapper()
            self.assertEqual([l for l in self.got() if l.startswith("gstate")], ["gstate --kv --prs %s" % self.list], kind)

    def test_the_wrapper_rc_is_2_when_the_step_fails(self):
        bad = self.stub("gstate_bad.py", "gstate", rc=2)
        rc, o, e = self.run_wrapper(PR_MERGED_GSTATE=bad)
        self.assertEqual(rc, 2, o + e)
        self.assertEqual(len(self.got()), 3)      # the linker and the mover still ran
        self.assertIn("gstate=2", self.log_lines()[-1])

    def test_a_missing_gh_state_tool_is_not_checked_and_the_others_run(self):
        rc, o, e = self.run_wrapper(PR_MERGED_GSTATE=os.path.join(self.d, "nope.py"))
        self.assertEqual(rc, 2, o + e)
        self.assertEqual(sum(1 for l in o.splitlines() if "NOT CHECKED" in l), 1, o)
        self.assertEqual(self.got(), ["link --prs %s" % self.list, "move --kv --prs %s" % self.list])
        self.assertIn("gstate=absent", self.log_lines()[-1])

    def test_a_stale_list_skips_the_step(self):
        self.fresh_list(age=3 * 3600)
        self.run_wrapper()
        self.assertEqual(self.got(), [])
        self.assertIn("gstate=skipped", self.log_lines()[-1])

    def test_the_log_line_has_the_gstate_field(self):
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        lines = self.log_lines()
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"^\S+ mode=dry mover_mode=dry feed=2 fresh=0 link=0 mover=0 gstate=0 rc=0 note=feed-failed-old-list-kept-under-2h$")
        os.remove(self.log)
        self.run_wrapper()
        self.assertEqual(len(self.log_lines()), 1)


def rows25(n=25):
    rows, prs = {}, {}
    for i in range(1, n + 1):
        rows[str(i)] = dict(row=i, stage=2, pr=100 + i, title="t", owner="o", stage_numbering=2)
        prs[str(100 + i)] = rec(checks=None, title="Row %d" % i)
    return rows, prs


def counting_reader():
    seen = []

    def read(head):
        seen.append(head)
        return [list(r) for r in RUNS], None
    read.seen = seen
    return read


def one_run(k, prs, reader, **kw):
    feed, _w = m5.feed_to_prs(feed_of(prs))
    return mg.run(k, {t: k.bucket.row(t) for t in list(k.bucket.d)}, feed, apply=True, reader=reader, **kw)


class Cap(unittest.TestCase):
    def setUp(self):
        rows, self.prs = rows25()
        self.k = fk.kvl(rows)

    def test_the_dume_reads_are_capped_per_run(self):
        rd = counting_reader()
        lines, nc, w = one_run(self.k, self.prs, rd)
        self.assertEqual(len(rd.seen), mg.MAX_ROWS)
        self.assertEqual((mg.MAX_ROWS, mg.MAX_SECONDS), (10, 600))
        over = [l for l in lines if l.startswith("NOT CHECKED")]
        self.assertEqual(len(over), 15)
        self.assertTrue(all("cap" in l for l in over), over)
        self.assertEqual((nc, w), (15, 10))      # nc > 0 makes main() rc 2

    def test_the_time_cap_stops_the_reads(self):
        t = [0.0]

        def clock():
            return t[0]

        def slow(head):
            t[0] += 250      # each read takes 250 s
            return [list(r) for r in RUNS], None
        lines, nc, w = one_run(self.k, self.prs, slow, max_rows=100, max_seconds=600, clock=clock)
        self.assertEqual(w, 3)      # reads at 0, 250, 500 s; the next starts at 750 s >= 600
        self.assertTrue(all("cap" in l for l in lines if l.startswith("NOT CHECKED")))
        self.assertEqual(nc, 22)

    def test_the_rest_is_read_by_the_next_run(self):
        rd1 = counting_reader()
        _l, nc1, w1 = one_run(self.k, self.prs, rd1)
        self.assertEqual((len(rd1.seen), w1, nc1), (10, 10, 15))
        written = [t for t in self.k.bucket.d if self.k.bucket.row(t).get("gh_state")]
        self.assertEqual(len(written), 10)      # gh_state only for the rows read
        rd2 = counting_reader()
        _l, nc2, w2 = one_run(self.k, self.prs, rd2)
        self.assertEqual((len(rd2.seen), w2, nc2), (10, 10, 5))      # the 10 already written are not read again
        rd3 = counting_reader()
        _l, nc3, w3 = one_run(self.k, self.prs, rd3)
        self.assertEqual((len(rd3.seen), w3, nc3), (5, 5, 0))
        self.assertEqual(len([t for t in self.k.bucket.d if self.k.bucket.row(t).get("gh_state")]), 25)

    def test_main_takes_the_caps_and_ends_rc_2_when_rows_are_left(self):
        import json
        import tempfile
        rd = counting_reader()
        feed = feed_of(self.prs)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(feed, f)
        self.addCleanup(os.unlink, f.name)
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mg.main(["--kv", "--prs", f.name, "--max-rows", "3"], opener=lambda name, k=self.k: k, reader=rd)
        self.assertEqual(rc, 2)
        self.assertEqual(len(rd.seen), 3)
        self.assertEqual(len(re.findall(r"NOT CHECKED.*cap", buf.getvalue())), 22)


if __name__ == "__main__":
    unittest.main()
