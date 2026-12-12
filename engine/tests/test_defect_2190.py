"""Defect 2190: the sweep tick against stale and loose inputs. Stubs and tmp dirs only; no live file.
Already fixed on main before this row (re-checked, each has its own test file): defect 1 closed_by_hand (row 2166), defect 2 stale events file (rows 2168, 2233), defect 4 the loose done-check line (rows 2134, 2157), defect 5 the kill switch (row 2167), defect 8 closed_by_hand strings (row 2166).
Fixed here: defect 3 (a comment older than the stage entry), 6 (a cut older than the merge or with no time), 7 (NOT CHECKED in any case), 9 (sweep.json duplicates, texts, clocks and a skip that is a string), 12 (ticket keys).
Defect 11 (a dry run makes no outbox file, ruled): fixed here; the pinned asserts that expected the old behaviour are edited under the R4 request in the PR body.
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import sweep_readers, sweep_runner  # noqa: E402
from tests.test_g11_sweep_tick import Stub, row, read, good, NOW, H  # noqa: E402

SWEEP = sweep_runner.load()
HEAD = "a" * 40
SHA = "b" * 40
TAG = "v1.2.3"
ENTERED = NOW - 2 * H        # the row went into Merged here
RULES = sweep_readers.donecheck_rules()
AUTHOR, BY = RULES[0][0], RULES[1]


def stamp(sec):
    import datetime
    return datetime.datetime.fromtimestamp(sec, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def comment(body, at):
    return {"author": AUTHOR, "created_at": stamp(at), "body": body}


def box(ticket, *cs):
    return {"version": 2, "comments": {ticket: list(cs)}}


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        self.addCleanup(self.td.cleanup)
        open(os.path.join(self.sd, "closed-by-hand.jsonl"), "w").close()
        self.lines = []

    def go(self, rows, *args, **kw):
        self.kv = Stub(rows)
        self.lines.clear()
        kw.setdefault("now", NOW)
        kw.setdefault("env", {})
        kw.setdefault("gather", read)
        kw.setdefault("verify", good)
        kw.setdefault("events", {})
        return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, **kw)


class Defect2190(Base):
    def test_closed_by_hand_and_stale_inputs_are_handled(self):
        line = "APPROVE-DONECHECK 12 by %s" % BY
        # the old comment (before the row went into Merged) does not pass the ticket; a new one does
        old = sweep_readers.donecheck_data("12", box("12", comment(line, ENTERED - 3 * 86400)), ENTERED)
        self.assertEqual(old, {"verdict": None})
        self.assertIsNone(sweep_readers.donecheck_verdict(old))
        new = sweep_readers.donecheck_data("12", box("12", comment(line, ENTERED - 3 * 86400), comment(line, ENTERED + 60)), ENTERED)
        self.assertEqual(new, {"verdict": "pass"})
        # a new NOT-COMPLETE after the old APPROVE still wins, an old NOT-COMPLETE does not
        nc = "NOT-COMPLETE-DONECHECK 12 by %s" % BY
        self.assertEqual(sweep_readers.donecheck_data("12", box("12", comment(line, ENTERED - 9), comment(nc, ENTERED + 9)), ENTERED), {"verdict": "fail"})
        self.assertEqual(sweep_readers.donecheck_data("12", box("12", comment(nc, ENTERED - 9)), ENTERED), {"verdict": None})
        # end to end: the gather reads the row's entered; the old comment is NOT CHECKED for the ticket (no verdict)
        rows = {"12": row(5, entered=ENTERED)}
        g = sweep_tick.default_gather(rows, [], None, comments=box("12", comment(line, ENTERED - 3 * 86400)))
        self.assertEqual(g("donecheck", "12"), {"verdict": None})
        # a cut older than the merge, or with no time, is NOT CHECKED for that ticket; a newer cut is read
        cut = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": True, "actor": "x"}
        r5 = row(5, entered=ENTERED, gh_state={"merge_sha": SHA})
        ok = lambda rows_, tag, repo: {"released": ["12"]}      # noqa: E731
        self.assertIsNone(sweep_readers.cut_data(dict(cut, when=ENTERED - 1), "12", r5, "/r", ok))
        self.assertIsNone(sweep_readers.cut_data(cut, "12", r5, "/r", ok))
        self.assertIsNone(sweep_readers.cut_data(dict(cut, when="2026-12-01T10:00:00"), "12", r5, "/r", ok))      # no offset
        self.assertEqual(sweep_readers.cut_data(dict(cut, when=ENTERED + 1), "12", r5, "/r", ok), {"tag": TAG, "in_tag": True})
        self.assertEqual(sweep_readers.cut_data(dict(cut, when=stamp(ENTERED + 1).replace("Z", "+00:00")), "12", r5, "/r", ok), {"tag": TAG, "in_tag": True})
        # closed by hand (row field exactly true) at stage 5 with a fresh passing comment: no visit, and no gather is called for it (row 2166 skips it; here the reads must not even run)
        calls = []
        self.go({"1": row(5, entered=ENTERED, closed_by_hand=True)}, gather=lambda n, t: calls.append((n, t)) or {"x": 1}, events={"1": [{"event": "MERGED", "ts": ENTERED, "entered": ENTERED, "written": ENTERED}]})
        self.assertEqual(self.lines[-1].split()[:3], ["sweep", "tick", "visits=0"])
        self.assertEqual(calls, [])

    def test_comment_seconds_reads_the_real_comment_time_output(self):
        # the real producer (tools/sweep_comments.py) -> _comment_time -> _comment_seconds: the format is the one strptime reads, the seconds are the producer's
        import sweep_comments
        for ts in (0, 1, 1796119200, 1796119199, 4102444799):
            ents = sweep_comments.entries_of({"comments": [{"user": {"login": AUTHOR}, "created_at": ts, "body": "x"}]})
            at = sweep_readers._comment_time(ents[0]["created_at"])
            self.assertIsNotNone(at, ts)
            self.assertEqual(sweep_readers._comment_seconds(at), ts)
        # a producer text with an offset is written back as Z, and a text _comment_time refuses never reaches _comment_seconds
        ents = sweep_comments.entries_of({"comments": [{"user": AUTHOR, "created_at": "2026-12-01T12:00:00+02:00", "body": "x"}]})
        self.assertEqual(sweep_readers._comment_seconds(sweep_readers._comment_time(ents[0]["created_at"])), 1796119200)
        for bad in ("2026-12-01T10:00:00", "2026-12-01 10:00:00Z", "2026-13-01T10:00:00Z", "2026-12-01T10:00:00+00:00", 5, None):
            self.assertIsNone(sweep_readers._comment_time(bad), repr(bad))

    def test_the_done_check_line_is_anchored_and_the_flags_are_strict(self):
        base = "APPROVE-DONECHECK 12 by %s" % BY
        at = ENTERED + 5
        for bad in (base + " NOT COMPLETE", base + ": x", base + "/x", base + " ", " " * 4 + base, "> " + base, base.replace("APPROVE", "approve"), "APPROVE-DONECHECK 12.5 by %s" % BY, "APPROVE-DONECHECK 12. by %s" % BY, "x\v" + base):
            self.assertEqual(sweep_readers.donecheck_data("12", box("12", comment(bad, at)), ENTERED), {"verdict": None}, repr(bad))
        self.assertEqual(sweep_readers.donecheck_data("12", box("12", comment(base, at)), ENTERED), {"verdict": "pass"})
        self.assertEqual(sweep_readers.donecheck_data("12", box("12", {"author": "nobody-else", "created_at": stamp(at), "body": base}), ENTERED), {"verdict": None})
        # not checked in any case is the same word: a blocking check with it has no result, the rung is False
        for word in ("not checked", "NOT CHECKED", "Not checked", " not CHECKED "):
            r = {"stage": 3, "stage_numbering": 2, "entered": 1, "title": "t", "gh_state": {"head_sha": HEAD},
                 "qa": {HEAD[:8]: [{"check": c, "head": HEAD, "result": word if c == "ci" else "pass", "run_id": 1, "finished_at": "2026-12-01T10:00:00"} for c in ("test_honesty", "scope", "ci")]}}
            data = sweep_readers.checks_data(r)
            self.assertIsNotNone(data, repr(word))
            self.assertIs(sweep_readers.blocking_verdict(data), False, repr(word))
        # closed_by_hand: only true counts as closed; the other values are NOT CHECKED lines and the ticket is swept (the runner too)
        for v in ("false", "no", "0", "x", 1, [1]):
            tk, notes = sweep_tick.tickets_from_rows({"1": row(2, closed_by_hand=v)}, now=NOW)
            self.assertFalse(tk["1"]["closed_by_hand"], repr(v))
            self.assertEqual(len(notes), 1, repr(v))
        rep = sweep_runner.run({"1": {"stage": 2, "events": [], "entered": NOW, "closed_by_hand": "false"}}, NOW, read, good, sweep=SWEEP)
        self.assertEqual(rep["visits"], ["1"])

    def test_the_kill_switch_sweep_json_and_keys_are_validated(self):
        # kill switch: fail closed on every word but unset, empty and 0
        for v in ("true", "TRUE", "yes", "1 ", " 1", "on", "2"):
            self.assertTrue(sweep_tick.kill_on({"BIFROST_SWEEP_OFF": v}), repr(v))
        for v in ("", "0"):
            self.assertFalse(sweep_tick.kill_on({"BIFROST_SWEEP_OFF": v}), repr(v))

        # sweep.json: each bad shape is NOT CHECKED, exit 2, nothing swept
        def mk(fn):
            sw = copy.deepcopy(SWEEP)
            fn(sw)
            return sw
        bad = {
            "duplicate rung": mk(lambda s: s["rungs"].append(dict(s["rungs"][2]))),
            "gather missing": mk(lambda s: s["rungs"][2].pop("gather")),
            "verify as number": mk(lambda s: s["rungs"][2].update(verify=3)),
            "clocks as list": mk(lambda s: s.update(clocks=[])),
            "clock names as text": mk(lambda s: s["clocks"].update({"2": "BUILD_ENTRY_CHECKED"})),
            "hour NaN": mk(lambda s: s["rungs"][2].update(hour=float("nan"))),
            "skip as text": mk(lambda s: s.update(skip="closed_by_hand")),
        }
        for what, sw in bad.items():
            with mock.patch.object(sweep_runner, "load", return_value=sw):
                rc = self.go({"1": row(2)})
            self.assertEqual(rc, 2, what)
            self.assertEqual(len([x for x in self.lines if x.startswith("NOT CHECKED: sweep.json")]), 1, (what, self.lines))
            self.assertFalse([x for x in self.lines if x.startswith("sweep ")], (what, self.lines))
        # the runner itself refuses a skip that is a string (it would be a set of letters)
        with self.assertRaises(sweep_runner.DriverError):
            sweep_runner.run({"1": {"stage": 2, "events": [], "entered": NOW}}, NOW, read, good, sweep=dict(SWEEP, skip="closed_by_hand"))
        # ticket keys: only whole numbers without a leading zero are tickets
        rows = {k: row(2) for k in ("12.5", "row-12", "012", " 12", "0", "12")}
        tk, notes = sweep_tick.tickets_from_rows(rows, now=NOW, require_entered=True)
        self.assertEqual(list(tk), ["12"])
        self.assertEqual(len([n for n in notes if n.startswith("NOT CHECKED: row key")]), 5, notes)
        self.assertEqual(self.go(rows), 2)
        self.assertEqual(len([x for x in self.lines if x.startswith("NOT CHECKED: row key")]), 5, self.lines)

    def test_an_old_cut_is_not_checked_and_a_dry_run_creates_no_outbox(self):
        # the cut half of AP4 (defect 6) through the whole tick: an old cut and a cut with no time give NOT CHECKED for the ticket, never a pass
        r5 = row(5, entered=ENTERED, gh_state={"merge_sha": SHA})
        ev = {"7": [{"event": "MERGED", "ts": ENTERED, "entered": ENTERED, "written": ENTERED}]}
        base = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": True, "actor": "x"}
        out = {}
        for name, cut in (("old", dict(base, when=ENTERED - 1)), ("none", base), ("new", dict(base, when=NOW))):
            p = os.path.join(self.sd, "cut-%s.json" % name)
            Path(p).write_text(json.dumps(cut))
            git = mock.Mock(return_value=mock.Mock(returncode=1, stdout="", stderr=""))
            with mock.patch.object(sweep_tick, "GIT", mock.Mock(run=git)):
                self.go({"7": r5}, "--cut", p, "--repo", self.sd, events=ev, gather=None, verify=None)
            out[name] = [x for x in self.lines if "rung cut" in x or "gather cut was not read" in x]
        nc = ["sweep 7 stage 5 hour 2 rung cut not checked", "NOT CHECKED: ticket 7: gather cut was not read: %s"]
        self.assertEqual(out["old"], [nc[0], nc[1] % "the row entered after the cut was made"], out)
        self.assertEqual(out["none"], [nc[0], nc[1] % "the cut has no readable when"], out)
        self.assertFalse([x for x in out["new"] if x.startswith("NOT CHECKED: ticket 7: gather cut was not read")], out)

    def test_a_dry_run_creates_no_file_not_even_the_outbox(self):
        # defect 11 (ruled, #2190 comment 04:08): no --apply = only the lock is new; --board-outbox with no --apply prints the plan and makes no sqlite file
        clock = NOW - 5 * H - 10
        ev = {"101": [{"event": SWEEP["clocks"]["2"][0], "ts": clock, "entered": clock, "written": clock}]}
        box_path = os.path.join(self.sd, "orders.sqlite")
        movement = lambda n, t, d: False if n == "movement" else True      # noqa: E731
        before = sorted(os.listdir(self.sd))
        rc = self.go({"101": row(2)}, "--board-outbox", box_path, events=ev, verify=movement)
        self.assertEqual(rc, 0, self.lines)
        self.assertIn("sweep marker would queue red 101", self.lines)
        self.assertFalse(os.path.lexists(box_path), "the dry run made the outbox file")
        self.assertEqual(sorted(os.listdir(self.sd)), sorted(before + ["sweep-tick.lock"]))
        # a path that could not be opened is not even looked at in a dry run
        rc = self.go({"101": row(2)}, "--board-outbox", os.path.join(self.sd, "no-such-dir", "o.sqlite"), events=ev, verify=movement)
        self.assertEqual(rc, 0, self.lines)
        self.assertFalse(any(l.startswith("NOT CHECKED: --board-outbox") for l in self.lines), self.lines)
        self.assertFalse(os.path.lexists(os.path.join(self.sd, "no-such-dir")))

    def test_fresh_inputs_and_the_exact_one_still_work_2190(self):
        line = "APPROVE-DONECHECK 12 by %s" % BY
        self.assertEqual(sweep_readers.donecheck_data("12", box("12", comment(line, ENTERED + 1)), ENTERED), {"verdict": "pass"})
        self.assertEqual(sweep_readers.donecheck_data("12", box("12", comment(line, ENTERED + 1))), {"verdict": "pass"})      # no entered given: as before
        cut = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": True, "actor": "x", "when": ENTERED}
        r5 = row(5, entered=ENTERED, gh_state={"merge_sha": SHA})
        self.assertEqual(sweep_readers.cut_data(cut, "12", r5, "/r", lambda *a: {"not_in_tag": [{"ticket": "12"}]}), {"tag": TAG, "in_tag": False})
        self.assertTrue(sweep_tick.kill_on({"BIFROST_SWEEP_OFF": "1"}))
        self.assertIsNone(sweep_tick.sweep_why(SWEEP))      # the shipped sweep.json is good
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}]}
        self.assertEqual(self.go({"1": row(2)}, events=ev), 0)
        self.assertIn("sweep 1 stage 2 hour 2 rung gather_result_is_read pass".replace("gather_result_is_read", "build_progress"), self.lines)


if __name__ == "__main__":
    unittest.main()
