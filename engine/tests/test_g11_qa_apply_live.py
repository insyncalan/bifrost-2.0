"""G11 row R4 (plan row 1889): the QA results log on the KV row (qa[head8], qa_events), the verdict move 3 -> 4 / 3 -> 2 and `tools/qa_tick.py --apply`. Fake KV only (tests/kvfake_merge.py): nothing real is opened or written."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, qa, qa_apply, qa_record as rec  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import qa_tick as cli  # noqa: E402

H, H2 = "a" * 40, "b" * 40
H8 = H[:8]
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
AT = "2026-11-30T01:00:00+00:00"
NOW = 1_800_000_000


def ln(check, result="pass", head=H, run_id=1, **kw):
    return dict({"check": check, "ticket": "1", "head": head, "result": result, "run_id": run_id, "finished_at": AT}, **kw)


ALL3 = [ln(c) for c in ("test_honesty", "scope", "ci")]


def order(lines=None, need=NEED):
    return {"ticket": "1", "need": dict(need), "lines": list(ALL3 if lines is None else lines)}


def row(**kw):
    return dict({"row": 1, "stage": 3, "sub_state": "qa", "qa_assignee": "hawkeye", "stage_numbering": 2, "gh_state": {"head_sha": H}}, **kw)


def put(k, apply=True, o=None, ev=None, now=NOW):
    return rec.write_qa_record(k, "1", o or order(), ev, now, apply=apply)


class Results(unittest.TestCase):
    def test_lines_are_stored_by_head8_and_a_repeat_is_stored_once(self):
        k = fk.kvl({"1": row()})
        r = put(k)
        self.assertEqual((r["applied"], r["stored"]), (True, 3))
        got = k.bucket.row("1")["qa"][H8]
        self.assertEqual(sorted(x["check"] for x in got), ["ci", "scope", "test_honesty"])
        self.assertEqual(set(got[0]), {"check", "head", "result", "run_id", "finished_at"})
        self.assertEqual(k.qa_results("1", H8), got)                       # the existing reader finds them
        # a repeat of one line (same check, same run id): stored once, even when it comes with a new line
        k2 = fk.kvl({"1": row()})
        put(k2, o=order([ln("test_honesty"), ln("test_honesty")]))
        self.assertEqual(len(k2.bucket.row("1")["qa"][H8]), 1)
        put(k2, o=order([ln("test_honesty"), ln("scope")]))
        self.assertEqual(sorted(x["check"] for x in k2.bucket.row("1")["qa"][H8]), ["scope", "test_honesty"])
        self.assertEqual(k2.bucket.row("1")["stage"], 3)                  # no verdict yet (ci owed): no move, no event
        self.assertNotIn("qa_events", k2.bucket.row("1"))

    def test_a_new_run_of_a_check_is_a_new_line(self):
        k = fk.kvl({"1": row()})
        put(k, o=order([ln("test_honesty", "not checked", run_id=1)]))
        put(k, o=order([ln("test_honesty", "pass", run_id=2)]))
        self.assertEqual(len(k.bucket.row("1")["qa"][H8]), 2)

    def test_a_stale_head_line_is_never_stored(self):
        k = fk.kvl({"1": row()})
        r = put(k, o=order([ln("test_honesty"), ln("scope", head=H2)]))
        self.assertEqual((r["stored"], r["stale"]), (1, 1))
        self.assertEqual([x["check"] for x in k.bucket.row("1")["qa"][H8]], ["test_honesty"])
        self.assertNotIn(H2[:8], k.bucket.row("1")["qa"])
        k2 = fk.kvl({"1": row()})
        r = put(k2, o=order([ln("scope", head=H2)]))                       # only stale lines: refused, nothing written
        self.assertTrue(r["refused"] and not r["applied"])
        self.assertTrue(r["notes"][0].startswith("REFUSED: the facts are for another head"))
        self.assertEqual(k2.bucket.updates, [])

    def test_a_server_line_or_an_unknown_check_is_refused_never_stored(self):
        k = fk.kvl({"1": row()})
        r = put(k, o=order(ALL3 + [ln("server", "fail")]))
        self.assertTrue(r["notes"][0].startswith("REFUSED: a server line never reaches the row"))
        r = put(k, o=order(ALL3 + [ln("mac")]))
        self.assertTrue(r["notes"][0].startswith("NOT CHECKED: unknown check"))
        self.assertEqual(k.bucket.updates, [])

    def test_a_later_by_eye_line_goes_in_the_same_list_without_a_schema_change(self):
        need = dict(NEED, by_eye=True)
        k = fk.kvl({"1": row()})
        r = put(k, o=order(need=need))
        self.assertEqual((r["verdict"], r["moved_to"]), (None, None))     # by_eye owed: waits
        put(k, o=order([ln("by_eye")], need=need))
        r = k.bucket.row("1")
        self.assertEqual(sorted(x["check"] for x in r["qa"][H8]), ["by_eye", "ci", "scope", "test_honesty"])
        self.assertEqual((r["stage"], r["qa_events"][-1]["type"]), (4, "QA_PASSED"))

    def test_a_qa_field_of_the_wrong_shape_is_not_checked_and_left(self):
        for bad in ({"qa": [1]}, {"qa": {H8: "x"}}, {"qa_events": {"a": 1}}):
            k = fk.kvl({"1": row(**bad)})
            r = put(k)
            self.assertTrue(r["notes"][0].startswith("NOT CHECKED: the row's qa"), bad)
            self.assertEqual(k.bucket.updates, [])

    def test_qa_record_keeps_the_merge_event_marker(self):
        mark = {"pr": 77, "merged_at": "2026-11-30T01:00:00Z", "sha": H}
        for o in (order(), order([ln("test_honesty", "fail")]), order([ln("test_honesty")])):    # pass, fail, partial
            k = fk.kvl({"1": row(merge_event=dict(mark))})
            put(k, o=o)
            self.assertTrue(k.bucket.updates)
            self.assertEqual(k.bucket.row("1")["merge_event"], mark)


class Verdict(unittest.TestCase):
    def test_pass_needs_every_required_check_on_the_same_head(self):
        k = fk.kvl({"1": row()})
        r = put(k, o=order(ALL3[:2]))
        self.assertEqual((r["verdict"], r["moved_to"]), (None, None))
        r = put(k, o=order(ALL3[2:]))
        self.assertEqual((r["verdict"], r["moved_to"]), ("QA_PASSED", "4"))
        k2 = fk.kvl({"1": row()})
        r = put(k2, o=order(ALL3, need=dict(NEED, read=True)))            # a needed read that is owed holds the pass
        self.assertEqual(r["verdict"], None)
        k3 = fk.kvl({"1": row()})
        r = put(k3, o=order([ln("test_honesty"), ln("scope"), ln("ci", "not checked")]))
        self.assertEqual(r["verdict"], None)                              # not checked is never a pass

    def test_a_scope_pass_with_extra_files_makes_the_read_required(self):
        k = fk.kvl({"1": row()})
        r = put(k, o=order([ln("test_honesty"), ln("scope", extra_files=["x.py"]), ln("ci")]))
        self.assertEqual(r["verdict"], None)
        self.assertEqual(k.bucket.row("1")["qa"][H8][1]["extra_files"], ["x.py"])

    def test_a_result_of_an_old_head_never_counts(self):
        old = [dict(ln(c), head=H2) for c in ("test_honesty", "scope", "ci")]
        k = fk.kvl({"1": row(qa={H8: old})})                              # stored lines under this head8 that belong to another full head
        r = put(k, o=order([ln("test_honesty")]))
        self.assertEqual(r["verdict"], None)
        self.assertEqual(k.bucket.row("1")["stage"], 3)
        # an old head's scope line that carried extra files must not demand a read of the new head
        k2 = fk.kvl({"1": row(qa={H8: [dict(ln("scope", head=H2, extra_files=["x.py"]))]})})
        self.assertEqual(put(k2)["verdict"], "QA_PASSED")

    def test_a_failed_check_fails_even_when_others_are_owed(self):
        k = fk.kvl({"1": row()})
        r = put(k, o=order([ln("scope", "fail")]))
        self.assertEqual((r["verdict"], r["moved_to"]), ("QA_FAILED", "2"))

    def test_a_newer_pass_of_the_same_check_replaces_an_older_fail(self):
        k = fk.kvl({"1": row()})
        put(k, o=order([ln("test_honesty", "fail", run_id=1, finished_at="2026-11-30T01:00:00+00:00")]))
        # the first fail already failed the row; a rerun on a row that was moved back is a different row state: here the row is rebuilt at 3
        k2 = fk.kvl({"1": row(qa={H8: [dict(ln("test_honesty", "fail", run_id=1), finished_at=100)]})})
        r = put(k2, o=order([ln("test_honesty", run_id=2, finished_at="2026-12-01T00:00:00+00:00"), ln("scope"), ln("ci")]))
        self.assertEqual(r["verdict"], "QA_PASSED")


class FinishedAt(unittest.TestCase):
    def test_a_line_with_no_readable_finished_at_never_gives_a_pass(self):
        bad = {"missing": None, "garbage": "not a time", "bool": True, "nan": float("nan")}
        for name, v in bad.items():
            k = fk.kvl({"1": row()})
            lines = [ln("test_honesty"), ln("scope", finished_at=v), ln("ci")]
            if name == "missing":
                lines[1].pop("finished_at")
            r = put(k, o=order(lines))
            self.assertEqual((r["verdict"], r["moved_to"], r["changed"], r["refused"], k.bucket.updates), (None, None, False, True, []), name)
            self.assertEqual(r["notes"], ["NOT CHECKED: no readable finished_at on the stored line of scope: no verdict, nothing moved"], name)
            self.assertEqual(k.bucket.row("1"), row(), name)                 # nothing stored, no move

    def test_a_stored_line_with_no_readable_finished_at_holds_the_pass_until_a_newer_run_replaces_it(self):
        k = fk.kvl({"1": row(qa={H8: [dict(ln("scope"), finished_at="garbage")]})})
        r = put(k, o=order([ln("test_honesty"), ln("ci")]))
        self.assertEqual((r["verdict"], r["moved_to"], k.bucket.updates), (None, None, []))
        self.assertTrue(r["notes"][0].startswith("NOT CHECKED: no readable finished_at on the stored line of scope"))
        r = put(k, o=order([ln("test_honesty"), ln("scope", run_id=2), ln("ci")]))      # a newer run of scope with a real time wins
        self.assertEqual((r["verdict"], r["moved_to"]), ("QA_PASSED", "4"))

    def test_a_bad_finished_at_does_not_hide_a_fail(self):
        k = fk.kvl({"1": row()})
        r = put(k, o=order([ln("ci", "fail", finished_at=None)]))
        self.assertEqual((r["verdict"], r["moved_to"]), ("QA_FAILED", "2"))

    def test_a_newer_stored_fail_with_a_bad_time_holds_the_pass(self):        # read point 1a: a bad-time fail sorts oldest and qa.latest ignored it
        for v in ("garbage", None):
            k = fk.kvl({"1": row(qa={H8: [ln("scope"), dict(ln("scope", "fail", run_id=2), finished_at=v)]})})
            r = put(k, o=order([ln("test_honesty"), ln("ci")]))
            self.assertEqual((r["verdict"], r["moved_to"], k.bucket.updates), (None, None, []), v)
            self.assertEqual(r["notes"], ["NOT CHECKED: no readable finished_at on the stored line of scope: no verdict, nothing moved"], v)

    def test_a_bad_time_line_after_a_readable_winner_in_the_list_holds_the_pass(self):
        k = fk.kvl({"1": row(qa={H8: [ln("ci", run_id=5), dict(ln("ci", run_id=2), finished_at="garbage")]})})
        r = put(k, o=order([ln("test_honesty"), ln("scope")]))
        self.assertEqual((r["verdict"], k.bucket.updates), (None, []))
        self.assertTrue(r["notes"][0].startswith("NOT CHECKED: no readable finished_at on the stored line of ci"))

    def test_a_replaced_bad_time_pass_line_older_in_the_list_does_not_hold(self):
        k = fk.kvl({"1": row(qa={H8: [dict(ln("ci", run_id=1), finished_at="garbage"), ln("ci", run_id=2)]})})
        self.assertEqual(put(k, o=order([ln("test_honesty"), ln("scope")]))["verdict"], "QA_PASSED")

    def test_a_read_required_by_extra_files_with_a_bad_time_holds_the_pass(self):   # read point 1b: need has read False, extra_files make it required
        for v in ("garbage", None):
            k = fk.kvl({"1": row()})
            r = put(k, o=order([ln("test_honesty"), ln("scope", extra_files=["x.py"]), ln("ci"), dict(ln("read"), finished_at=v)]))
            self.assertEqual((r["verdict"], r["moved_to"], k.bucket.updates), (None, None, []), v)
            self.assertEqual(r["notes"], ["NOT CHECKED: no readable finished_at on the stored line of read: no verdict, nothing moved"], v)
        k = fk.kvl({"1": row()})
        self.assertEqual(put(k, o=order([ln("test_honesty"), ln("scope", extra_files=["x.py"]), ln("ci"), ln("read")]))["verdict"], "QA_PASSED")

    def test_iso_text_and_whole_seconds_are_readable(self):
        for v in (AT, 1_800_000_000, 1.5):
            k = fk.kvl({"1": row()})
            self.assertEqual(put(k, o=order([ln("test_honesty"), ln("scope", finished_at=v), ln("ci")]))["verdict"], "QA_PASSED", v)


    def test_a_finished_at_of_10_pow_400_is_not_checked_never_an_exception(self):
        cl = Cli("main")                                                                      # the Cli helper: main() with the fake KV
        cl.setUp()
        self.addCleanup(cl.tmp.cleanup)
        for v in (10**400, "1" * 400, 1e400):
            k = fk.kvl({"1": row(), "2": row()})
            lines = ALL3 + [dict(ln("scope", "fail", run_id=2), finished_at=v)]
            code, out, _ = cl.main(k, {"1": facts(lines=lines), "2": facts()}, "--apply", "--state", os.path.join(cl.tmp.name, "s%s.json" % len(str(v))))
            if v == "1" * 400:
                continue                                                                      # parses as a date text, not a huge number: only no exception is owed
            self.assertEqual((code, k.bucket.updates), (2, ["2"]), v)
            self.assertEqual(k.bucket.row("1"), row(), v)
            self.assertIn("NOT CHECKED: ticket 1: no readable finished_at on a line of scope in the facts", out)
        for v in (10**400, 1e400):
            self.assertEqual(qa._when({"finished_at": v})[0], float("-inf"), v)
            self.assertFalse(rec._readable_at(v), v)
        qa._when({"finished_at": "1" * 400})
        rec._readable_at("1" * 400)


class Apply(unittest.TestCase):
    def test_qa_record_numbers_its_moves_through_plan_move(self):
        for to_stage, o, ev in ((4, order(), None), (2, order([ln("test_honesty")]), {"type": "QA_FAILED", "ticket": "1", "head_sha": H})):
            k = fk.kvl({"1": row(stage_numbering=2)})
            put(k, o=o, ev=ev)
            new = k.bucket.row("1")
            self.assertEqual((new["stage"], new.get("sub_state"), new["stage_numbering"]), (to_stage, "ready_to_merge" if to_stage == 4 else None, 2))   # the new numbers, the marker kept
        old = fk.kvl({"1": {k: v for k, v in row().items() if k != "stage_numbering"}})
        put(old)
        self.assertEqual(old.bucket.row("1")["stage"], 3)                    # no marker: refused (row 1878 step 6b), nothing written, the row stays

    def test_a_server_fail_logs_the_run_id_of_the_newest_server_line_of_the_head(self):
        ev = {"type": "QA_FAILED", "ticket": "1", "head_sha": H}
        k = fk.kvl({"1": row()})
        put_ = rec.write_qa_record(k, "1", order([]), ev, NOW, apply=True, server_run=7)
        self.assertEqual(k.bucket.row("1")["qa_events"][0], {"type": "QA_FAILED", "head8": H8, "ts": NOW, "results": [], "cause": "server", "server_run_id": 7})
        self.assertTrue(put_["applied"])
        lines = [ln("server", "pass", run_id=3, finished_at="2026-11-30T01:00:00+00:00"), ln("server", "fail", run_id=9, finished_at="2026-11-30T03:00:00+00:00"),
                 ln("server", "fail", run_id=12, head=H2, finished_at="2026-12-01T03:00:00+00:00"), ln("ci")]
        self.assertEqual(rec.server_run_id(lines, H), 9)                     # the newest of THIS head, not run 12 of another head
        self.assertIsNone(rec.server_run_id([ln("ci")], H))
        self.assertIsNone(rec.server_run_id([ln("server", run_id=True)], H))
        # a QA_PASSED entry never carries it
        k2 = fk.kvl({"1": row()})
        rec.write_qa_record(k2, "1", order(), None, NOW, apply=True, server_run=7)
        self.assertNotIn("server_run_id", k2.bucket.row("1")["qa_events"][0])

    def test_a_server_fail_moves_the_row_to_2(self):
        k = fk.kvl({"1": row()})
        ev = {"type": "QA_FAILED", "ticket": "1", "head_sha": H}
        r = put(k, o=order([ln("test_honesty")]), ev=ev)
        new = k.bucket.row("1")
        self.assertEqual((r["verdict"], r["moved_to"], new["stage"]), ("QA_FAILED", "2", 2))
        self.assertNotIn("sub_state", new)
        self.assertEqual(new["qa_events"][0], {"type": "QA_FAILED", "head8": H8, "ts": NOW, "results": ["test_honesty:1"], "cause": "server"})
        self.assertNotIn("server", json.dumps(new["qa"]))                  # the server line is in no list
        # a server fail on a row with no ledger line at all
        k2 = fk.kvl({"1": row()})
        r = put(k2, o=order([]), ev=ev)
        self.assertEqual((r["moved_to"], k2.bucket.row("1")["qa_events"][0]["results"]), ("2", []))
        # an event of another head is dropped, never a fail
        k3 = fk.kvl({"1": row()})
        r = put(k3, o=order([]), ev=dict(ev, head_sha=H2))
        self.assertTrue(r["refused"])
        self.assertEqual(k3.bucket.updates, [])

    def test_pass_moves_3_to_4_and_a_row_not_at_3_is_not_moved(self):
        k = fk.kvl({"1": row()})
        r = put(k)
        new = k.bucket.row("1")
        self.assertEqual((r["verdict"], new["stage"], new["sub_state"]), ("QA_PASSED", 4, "ready_to_merge"))   # engine 4 = stage 4 under the new numbers
        self.assertEqual(kv_ledger.row_engine_stage(new)[0], 4)
        for bad in (row(stage=2, sub_state=None), row(stage=2), row(stage=0)):
            bad.pop("sub_state", None)
            k2 = fk.kvl({"1": bad})
            r = put(k2)
            self.assertTrue(r["refused"] and r["notes"][0].startswith("REFUSED: the row is at engine stage"), bad)
            self.assertEqual(k2.bucket.updates, [])
        k3 = fk.kvl({"1": row(stage=3, stage_numbering=2, sub_state="qa")})   # new numbering: engine 3 -> engine 4 = stage 4
        self.assertEqual(put(k3)["moved_to"], "4")
        self.assertEqual(k3.bucket.row("1")["stage"], 4)

    def test_a_row_head_that_is_missing_or_not_a_sha_is_not_checked(self):
        for g in ({}, {"head_sha": "abc"}, {"head_sha": 5}):
            k = fk.kvl({"1": row(gh_state=g)})
            r = put(k)
            self.assertTrue(r["notes"][0].startswith("NOT CHECKED: the row's head sha"), g)
        self.assertTrue(put(fk.kvl({"1": row()}), o={"ticket": "1", "need": {"ci": True}, "lines": []})["notes"][0].startswith("NOT CHECKED: the order needs"))

    def test_verdict_is_logged_in_the_same_write_as_the_move(self):
        k = fk.kvl({"1": row()})
        r = put(k)
        self.assertEqual(k.bucket.updates, ["1"])                          # ONE guarded update carries results, verdict log and move
        new = k.bucket.row("1")
        self.assertEqual((new["stage"], len(new["qa"][H8])), (4, 3))
        self.assertEqual(new["qa_events"], [{"type": "QA_PASSED", "head8": H8, "ts": NOW, "results": ["ci:1", "scope:1", "test_honesty:1"]}])
        self.assertEqual(r["rev"], k.bucket.rev)

    def test_the_write_is_compare_and_set_on_the_revision_read(self):
        k = fk.kvl({"1": row()})
        k.bucket.before_update = lambda key: k.bucket.d.__setitem__(key, (json.dumps(row(title="moved")).encode(), 99))   # someone else wrote first
        with self.assertRaises(fk.WrongLast):
            put(k)
        self.assertEqual(k.bucket.row("1")["title"], "moved")             # nothing of ours was written

    def test_dry_writes_nothing_and_says_what_it_would_write(self):
        k = fk.kvl({"1": row()})
        r = put(k, apply=False)
        self.assertEqual((r["changed"], r["applied"], r["moved_to"], k.bucket.updates), (True, False, "4", []))
        self.assertEqual(k.bucket.row("1"), row())

    def test_rerun_writes_nothing(self):
        for o, ev in ((order(), None), (order([ln("test_honesty")]), {"type": "QA_FAILED", "ticket": "1", "head_sha": H})):
            k = fk.kvl({"1": row()})
            put(k, o=o, ev=ev)
            after = k.bucket.row("1")
            r = put(k, o=o, ev=ev)
            self.assertEqual((r["changed"], r["applied"], r["refused"]), (False, False, False))
            self.assertEqual(r["notes"], ["already recorded: no change"])
            self.assertEqual((k.bucket.updates, k.bucket.row("1")), (["1"], after))

    def test_a_row_that_failed_and_was_rebuilt_logs_a_new_event_and_keeps_the_last_10(self):
        k = fk.kvl({"1": row(qa_events=[{"type": "QA_FAILED", "head8": "%08d" % i, "ts": i, "results": []} for i in range(10)])})
        put(k)
        ev = k.bucket.row("1")["qa_events"]
        self.assertEqual((len(ev), ev[0]["head8"], ev[-1]["type"]), (10, "00000001", "QA_PASSED"))

    def test_drive_apply_marks_the_key_done_only_after_the_write(self):
        k = fk.kvl({"1": row()})
        out = []
        facts = lambda t: {"head": H, "need": NEED, "lines": ALL3}          # noqa: E731
        rep = qa_apply.drive_apply(["1"], facts, live=True, apply=rec.make_apply(k, NOW, out), done=[])
        self.assertEqual((rep["applied"], len(rep["done"]), out[0]["moved_to"]), (["1"], 1, "4"))
        rep2 = qa_apply.drive_apply(["1"], facts, live=True, apply=rec.make_apply(k, NOW, out), done=rep["done"])
        self.assertEqual((rep2["applied"], rep2["skipped"], k.bucket.updates), ([], ["1"], ["1"]))
        k2 = fk.kvl({"1": row(stage=2)})
        rep3 = qa_apply.drive_apply(["1"], facts, live=True, apply=rec.make_apply(k2, NOW, []), done=[])
        self.assertEqual((rep3["applied"], rep3["done"], len(rep3["not_checked"])), ([], [], 1))


def facts(head=H, lines=None, need=NEED):
    f = {"head": head, "need": need, "lines": ALL3 if lines is None else lines}
    return {"start": {"repo": "/r", "head": head, "base": "c" * 40, "verdict_heads": [], "facts_verdict": False},
            "named": {"body": "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n", "added": ["tests/test_p3_x.py::test_one"]},
            "reads": {"head": head, "need": need, "reads": [], "oks": [], "author": "x"},
            "order": dict(f), "apply": dict(f)}


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state.json")

    def main(self, k, facts_obj, *args):
        fp = os.path.join(self.tmp.name, "f.json")
        Path(fp).write_text(json.dumps(facts_obj))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: k), mock.patch.object(k, "close", lambda: None), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--kv", "--facts", fp, *args])
        return code, out.getvalue(), err.getvalue()

    def test_apply_writes_results_and_moves_only_the_apply_step(self):
        k = fk.kvl({"1": row(), "2": row(stage=2, sub_state=None), "3": row()})
        k.bucket.d["2"] = (json.dumps({"row": 2, "stage": 2, "stage_numbering": 2}).encode(), 2)
        code, out, _ = self.main(k, {"1": facts(), "3": facts(lines=ALL3 + [ln("server", "fail")])}, "--apply", "--state", self.state)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(k.bucket.updates), ["1", "3"])             # one write per ticket in QA, none for the ticket at 2
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("1")["qa_events"][0]["type"]), (4, "QA_PASSED"))
        self.assertEqual((k.bucket.row("3")["stage"], k.bucket.row("3")["qa_events"][0]["type"]), (2, "QA_FAILED"))
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual(sorted(w["ticket"] for w in rep["writes"]), ["1", "3"])
        self.assertEqual(len(rep["plan"]["start"]), 2)                     # start, named, reads and order only RECORD
        self.assertEqual(len(rep["plan"]["order"]), 2)
        self.assertEqual(rep["plan"]["apply"], [])                         # the apply step wrote instead of recording
        self.assertEqual(len(json.loads(Path(self.state).read_text())["apply_done"]), 2)

    def test_the_server_run_id_of_the_facts_is_in_the_qa_events_entry(self):
        k = fk.kvl({"1": row()})
        lines = ALL3 + [ln("server", "pass", run_id=3, finished_at="2026-11-30T01:00:00+00:00"), ln("server", "fail", run_id=9, finished_at="2026-11-30T03:00:00+00:00")]
        code, out, _ = self.main(k, {"1": facts(lines=lines)}, "--apply", "--state", self.state)
        self.assertEqual(code, 0)
        self.assertEqual(k.bucket.row("1")["qa_events"][0]["server_run_id"], 9)
        self.assertEqual(k.bucket.row("1")["qa_events"][0]["cause"], "server")

    def test_one_bad_row_is_not_checked_for_that_ticket_only_no_exception_other_tickets_written_state_exact(self):
        k = fk.kvl({"1": row(), "2": row(), "7": row()})
        k.bucket.d["7"] = (json.dumps({"row": 7, "stage": 99}).encode(), 2)          # a row outside the stage range
        k.bucket.d["8"] = (json.dumps("not a row").encode(), 2)                      # a row that is not an object
        code, out, _ = self.main(k, {"1": facts(), "2": facts()}, "--apply", "--state", self.state)
        self.assertEqual((code, sorted(k.bucket.updates)), (2, ["1", "2"]))
        rep = json.loads(out.split("\n", 1)[1])
        self.assertTrue(any(isinstance(n, str) and "7" in n and n.startswith("NOT CHECKED") for n in rep["not_checked"]), rep["not_checked"])
        self.assertEqual(sorted(w["ticket"] for w in rep["writes"]), ["1", "2"])
        done = json.loads(Path(self.state).read_text())["apply_done"]
        self.assertEqual(sorted(x.split("|")[0] for x in done), ["1", "2"])           # exactly what was written
        code, out, _ = self.main(k, {"1": facts(), "2": facts()}, "--apply", "--state", self.state)   # a rerun neither double-writes nor loses
        self.assertEqual(sorted(k.bucket.updates), ["1", "2"])
        self.assertEqual(sorted(x.split("|")[0] for x in json.loads(Path(self.state).read_text())["apply_done"]), ["1", "2"])

    def test_bad_facts_of_one_ticket_do_not_stop_the_others(self):
        k = fk.kvl({"1": row(), "2": row(), "3": row()})
        bad_line, bad_need = facts(lines=ALL3 + ["x"]), facts(need=[1])
        code, out, _ = self.main(k, {"1": bad_line, "2": facts(), "3": bad_need}, "--apply", "--state", self.state)
        self.assertEqual((code, k.bucket.updates), (2, ["2"]))
        self.assertEqual([x.split("|")[0] for x in json.loads(Path(self.state).read_text())["apply_done"]], ["2"])

    def test_a_pass_that_stops_in_the_middle_keeps_the_keys_of_the_writes_that_returned(self):
        k = fk.kvl({"1": row(), "2": row()})
        real = rec.write_qa_record

        class Stop(BaseException):
            pass

        def second_stops(kvl, t, *a, **kw):
            if t == "2":
                raise Stop()
            return real(kvl, t, *a, **kw)
        with mock.patch.object(rec, "write_qa_record", second_stops), self.assertRaises(Stop):
            self.main(k, {"1": facts(), "2": facts()}, "--apply", "--state", self.state)
        self.assertEqual(k.bucket.updates, ["1"])
        self.assertEqual([x.split("|")[0] for x in json.loads(Path(self.state).read_text())["apply_done"]], ["1"])
        code, _, _ = self.main(k, {"1": facts(), "2": facts()}, "--apply", "--state", self.state)
        self.assertEqual((code, k.bucket.updates), (0, ["1", "2"]))                  # ticket 1 not written twice, ticket 2 not lost

    def test_a_second_apply_writes_nothing(self):
        k = fk.kvl({"1": row()})
        self.main(k, {"1": facts()}, "--apply", "--state", self.state)
        self.assertEqual(k.bucket.updates, ["1"])
        k.bucket.d["1"] = (json.dumps(dict(k.bucket.row("1"), stage=3, sub_state="qa")).encode(), 50)   # even with the row back at 3 the state keys hold
        code, out, _ = self.main(k, {"1": facts()}, "--apply", "--state", self.state)
        self.assertEqual((code, k.bucket.updates), (0, ["1"]))
        # and with no state kept, the row at 4 is not at stage 3 any more: still no write
        k2 = fk.kvl({"1": row()})
        self.main(k2, {"1": facts()}, "--apply", "--state", self.state + "2")
        self.main(k2, {"1": facts()}, "--apply", "--state", self.state + "3")
        self.assertEqual(k2.bucket.updates, ["1"])

    def test_apply_without_state_is_not_checked_exit_2_zero_puts(self):
        k = fk.kvl({"1": row()})
        code, out, _ = self.main(k, {"1": facts()}, "--apply")
        self.assertEqual((code, out.strip(), k.bucket.updates), (2, "1: " + cli.KV_LINE, []))

    def test_dry_run_makes_zero_puts(self):
        k = fk.kvl({"1": row()})
        code, out, _ = self.main(k, {"1": facts()})
        self.assertEqual((code, k.bucket.updates), (0, []))
        self.assertFalse(os.path.exists(self.state))
        code, out, _ = self.main(k, {"1": facts()}, "--state", self.state)   # --state without --apply is still a dry run
        self.assertEqual((code, k.bucket.updates, os.path.exists(self.state)), (0, [], False))

    def test_a_stale_head_is_refused_exit_1_and_the_other_ticket_goes_on(self):
        k = fk.kvl({"1": row(), "2": row()})
        code, out, _ = self.main(k, {"1": facts(head=H2, lines=[ln("test_honesty", head=H2)] + [ln(c, head=H2) for c in ("scope", "ci")]), "2": facts()}, "--apply", "--state", self.state)
        self.assertEqual((code, k.bucket.updates), (1, ["2"]))
        rep = json.loads(out.split("\n", 1)[1])
        self.assertTrue(rep["refused"][0].startswith("1: REFUSED: the facts are for another head"))
        self.assertEqual(rep["not_checked"], [])
        self.assertEqual(len(json.loads(Path(self.state).read_text())["apply_done"]), 1)   # the refused key is not done

    def test_a_failed_write_is_not_checked_exit_2_and_the_key_is_not_done(self):
        k = fk.kvl({"1": row()})
        k.bucket.before_update = lambda key: k.bucket.d.__setitem__(key, (json.dumps(row()).encode(), 99))
        code, out, _ = self.main(k, {"1": facts()}, "--apply", "--state", self.state)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(Path(self.state).read_text())["apply_done"], [])

    def test_a_bad_state_file_is_not_checked_exit_2(self):
        k = fk.kvl({"1": row()})
        for bad in ("not json", "[1]", json.dumps({"apply_done": [1]})):
            Path(self.state).write_text(bad)
            code, out, err = self.main(k, {"1": facts()}, "--apply", "--state", self.state)
            self.assertEqual((code, k.bucket.updates), (2, []), bad)
            self.assertTrue(err.startswith("not checked: state file"), bad)

    def test_state_in_a_missing_directory_is_not_checked_before_any_write(self):   # read point 2
        k = fk.kvl({"1": row()})
        bad = os.path.join(self.tmp.name, "nodir", "s.json")
        code, out, err = self.main(k, {"1": facts()}, "--apply", "--state", bad)
        self.assertEqual((code, k.bucket.updates), (2, []))
        self.assertEqual(out.strip(), "NOT CHECKED: --state directory %s does not exist or is not writable, nothing written" % os.path.dirname(bad))
        self.assertEqual(k.bucket.row("1"), row())

    def test_state_in_a_read_only_directory_is_not_checked_before_any_write(self):
        k = fk.kvl({"1": row()})
        with mock.patch.object(os, "access", lambda p, m: False):
            code, out, err = self.main(k, {"1": facts()}, "--apply", "--state", self.state)
        self.assertEqual((code, k.bucket.updates), (2, []))
        self.assertTrue(out.startswith("NOT CHECKED: --state directory "))

    def test_a_state_file_write_that_fails_is_not_checked_exit_2_and_names_the_keys(self):
        k = fk.kvl({"1": row()})
        with mock.patch.object(cli, "_write_state", side_effect=PermissionError("no")):
            code, out, err = self.main(k, {"1": facts()}, "--apply", "--state", self.state)
        self.assertEqual((code, k.bucket.updates), (2, ["1"]))
        last = out.strip().splitlines()[-1]
        self.assertTrue(last.startswith("NOT CHECKED: state file not written: PermissionError: the keys of the writes just made are ['"), last)

    def test_raw_bad_time_line_of_a_needed_check_is_not_checked_exit_2_zero_writes(self):    # read at b90f4455: scope pass run 1 + newer scope fail run 2 with a bad time
        for v in ("garbage", None):
            k = fk.kvl({"1": row(), "2": row()})
            if os.path.exists(self.state):
                os.remove(self.state)                                                          # a fresh state a round
            lines = ALL3 + [dict(ln("scope", "fail", run_id=2), finished_at=v)]
            code, out, _ = self.main(k, {"1": facts(lines=lines), "2": facts()}, "--apply", "--state", self.state)
            self.assertEqual((code, k.bucket.updates), (2, ["2"]), v)                         # ticket 1: zero writes; ticket 2 still written
            self.assertEqual(k.bucket.row("1"), row(), v)
            self.assertIn("NOT CHECKED: ticket 1: no readable finished_at on a line of scope in the facts: no verdict, nothing moved", out)
            self.assertEqual(k.bucket.row("2")["qa_events"][0]["type"], "QA_PASSED")
            self.assertEqual([x.split("|")[0] for x in json.loads(Path(self.state).read_text())["apply_done"]], ["2"])

    def test_a_held_ticket_counts_in_the_summary_not_checked_number(self):
        k = fk.kvl({"1": row()})
        bad = ALL3 + [dict(ln("scope", "fail", run_id=2), finished_at="garbage")]
        code, out, _ = self.main(k, {"1": facts(lines=bad)}, "--apply", "--state", self.state)
        self.assertEqual(code, 2)
        self.assertIn("QA tick (live): seen 0, started 0, applied 0, not checked 1: 1 apply", out.splitlines()[0])

    def test_a_pass_only_with_readable_times_still_passes_and_an_unneeded_bad_line_is_ignored(self):
        k = fk.kvl({"1": row(), "2": row()})
        extra = [dict(ln("read", run_id=4), finished_at="garbage"), dict(ln("by_eye", run_id=4), finished_at=None), dict(ln("scope", head=H2, run_id=7), finished_at="garbage")]
        code, out, _ = self.main(k, {"1": facts(), "2": facts(lines=ALL3 + extra)}, "--apply", "--state", self.state)
        self.assertEqual((code, sorted(k.bucket.updates)), (0, ["1", "2"]))
        self.assertEqual([k.bucket.row(t)["qa_events"][0]["type"] for t in "12"], ["QA_PASSED", "QA_PASSED"])

    def test_a_server_fail_or_a_needed_read_with_a_bad_time_is_not_checked(self):
        for extra, need, word in ((ln("server", "fail", finished_at="garbage"), NEED, "server"), (dict(ln("read"), finished_at=None), dict(NEED, read=True), "read")):
            k = fk.kvl({"1": row()})
            code, out, _ = self.main(k, {"1": facts(lines=ALL3 + [extra], need=need)}, "--apply", "--state", self.state)
            self.assertEqual((code, k.bucket.updates), (2, []), word)
            self.assertIn("no readable finished_at on a line of %s in the facts" % word, out)

    def test_no_secret_or_env_is_printed(self):
        k = fk.kvl({"1": row()})
        with mock.patch.dict(os.environ, {"NATS_URL": "nats://secret-host:1"}):
            code, out, err = self.main(k, {"1": facts()}, "--apply", "--state", self.state)
        self.assertNotIn("secret-host", out + err)


if __name__ == "__main__":
    unittest.main()
