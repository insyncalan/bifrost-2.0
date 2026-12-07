"""Row 2225, the part that stands alone: board_apply --kv also plans Team (AP2) and Release (AP3), hostile input is NOT CHECKED without a crash (AP6), and every NOT CHECKED line carries its cause with a clean board printing not_checked 0 (AP8). AP1, AP4, AP5 and AP7 are NOT BUILT (see the PR body). Nothing is opened, sent or written outside a scratch dir."""
import contextlib
import datetime
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import board_apply as ba  # noqa: E402

NOW = datetime.datetime(2026, 12, 7, 12, 0, tzinfo=ba.DUBAI)
REPO = "insyncalan/clark-plan"
OPTS = {"status": {}, "release": {"v1.2": "OPT_R12"}, "team": {"stark": "OPT_STARK", "friday": "OPT_FRIDAY"}}


def row(stage, **kw):
    return dict({"stage": stage, "stage_numbering": 2}, **kw)


def board(**by):
    return {str(n): {"status": s, "release": r} for n, (s, r) in by.items()}


def ids(*ns):
    return {str(n): "PVTI_%d" % n for n in ns}


class Stub:
    def __init__(self, rows):
        self._rows = rows
        self.closed = False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return []

    def close(self):
        self.closed = True


def boom(*a, **k):
    raise AssertionError("opened")


class Plan(unittest.TestCase):
    def test_kv_plan_plans_team_from_the_builder_and_names_an_unknown_one(self):
        rows = {"1": row(2, builder="stark"), "2": row(2, builder="friday"), "3": row(2, builder="nobody")}
        b = {"1": {"status": "2 Build", "release": None}, "2": {"status": "2 Build", "release": None}, "3": {"status": "2 Build", "release": None}}
        out = ba.kv_plan(rows, b, ids(1, 2, 3), OPTS, {})
        team = [o for o in out["orders"] if o["field"] == "team"]
        self.assertEqual([(o["ticket"], o["to"], o["option"], o["item"]) for o in team], [("1", "stark", "OPT_STARK", "PVTI_1"), ("2", "friday", "OPT_FRIDAY", "PVTI_2")])
        self.assertEqual(len(out["orders"]), 2)
        self.assertEqual(len(out["not_checked"]), 1)
        self.assertIn("ticket 3", out["not_checked"][0])
        self.assertIn("'nobody'", out["not_checked"][0])
        self.assertTrue(out["not_checked"][0].startswith("NOT CHECKED"))

    def test_team_with_no_team_key_in_the_options_is_not_checked_with_its_reason(self):
        out = ba.kv_plan({"1": row(2, builder="stark")}, board(**{"1": ("2 Build", None)}), ids(1), {"status": {}}, {})
        self.assertEqual(out["orders"], [])
        self.assertEqual(len(out["not_checked"]), 1)
        self.assertIn("no \"team\" key", out["not_checked"][0])

    def test_a_team_already_on_the_board_is_not_planned_again(self):
        out = ba.kv_plan({"1": row(2, builder="stark")}, board(**{"1": ("2 Build", None)}), ids(1), OPTS, {"1": "stark"})
        self.assertEqual((out["orders"], out["not_checked"]), ([], []))

    def test_kv_plan_plans_released_from_the_row_tag(self):
        rows = {"1": row(6, release="v1.2", builder="stark"), "2": row(6, builder="stark"), "3": row(5, release="v1.2", builder="stark")}
        b = board(**{"1": ("6 Released", None), "2": ("6 Released", None), "3": ("5 Merged", None)})
        out = ba.kv_plan(rows, b, ids(1, 2, 3), OPTS, {"1": "stark", "2": "stark", "3": "stark"})
        self.assertEqual([(o["ticket"], o["field"], o["to"], o["option"]) for o in out["orders"]], [("1", "release", "v1.2", "OPT_R12")])
        self.assertEqual(len(out["not_checked"]), 1)
        self.assertIn("ticket 2", out["not_checked"][0])
        self.assertIn("no release tag", out["not_checked"][0])

    def test_a_release_tag_with_no_option_id_is_not_checked_and_a_matching_release_is_same(self):
        rows = {"1": row(6, release="v9", builder="stark"), "2": row(6, release="v1.2", builder="stark")}
        out = ba.kv_plan(rows, board(**{"1": ("6 Released", None), "2": ("6 Released", "v1.2")}), ids(1, 2), OPTS, {"1": "stark", "2": "stark"})
        self.assertEqual(out["orders"], [])
        self.assertEqual(len(out["not_checked"]), 1)
        self.assertIn("'v9'", out["not_checked"][0])

    def test_the_release_note_line_is_still_printed(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = os.path.join(d.name, "b.json")
        with open(p, "w") as f:
            json.dump([{"id": "PVTI_1", "type": "Issue", "status": "1 Ready for Build", "content": {"repository": REPO, "number": 1}}], f)
        out = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub({"1": row(1)})), contextlib.redirect_stdout(out):
            ba.main(["--kv", "--board-json", p], clock=lambda: NOW)
        self.assertIn(ba.KV_RELEASE_NOTE, out.getvalue())

    def test_the_old_three_argument_call_plans_the_status_only(self):
        out = ba.kv_plan({"1": row(6, release="v1.2", builder="stark")}, board(**{"1": ("5 Merged", None)}), ids(1))
        self.assertEqual([o["field"] for o in out["orders"]], ["status"])


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.board = os.path.join(self.d.name, "b.json")
        self.opts = os.path.join(self.d.name, "o.json")

    def put(self, path, data):
        with open(path, "w") as f:
            json.dump(data, f)

    def run_main(self, rows, args=()):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub(rows)), mock.patch.object(sqlite3, "connect", boom), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ba.main(["--kv", "--board-json", self.board] + list(args), clock=lambda: NOW)
        return rc, out.getvalue(), err.getvalue()


class Hostile(Base):
    def test_hostile_board_input_is_not_checked_without_a_crash(self):
        def it(n, st, iid="PVTI_%d"):
            return {"id": iid % n if "%" in iid else iid, "type": "Issue", "status": st, "content": {"repository": REPO, "number": n}}
        # 1 item with no id
        noid = it(1, "1 Ready for Build")
        del noid["id"]
        self.put(self.board, [noid])
        rc, out, err = self.run_main({"1": row(2)})
        self.assertEqual(rc, 2, out + err)
        self.assertIn("no project item id", out)
        self.assertNotIn("would set", out)
        self.assertNotIn("Traceback", out + err)
        # 2 status None and 3 status bool: the board file is not readable as a board
        for bad in (None, True):
            self.put(self.board, [it(1, bad)])
            rc, out, err = self.run_main({"1": row(2)})
            self.assertEqual(rc, 2, out + err)
            self.assertIn("NOT CHECKED", out)
            self.assertNotIn("would set", out)
            self.assertNotIn("Traceback", out + err)
        # 4 a ticket key that is not a digit string
        self.put(self.board, [it(1, "1 Ready for Build")])
        rc, out, err = self.run_main({"1x": row(2), "../9": row(2)})
        self.assertEqual(rc, 2, out + err)
        self.assertIn("key '1x'", out)
        self.assertNotIn("would set", out)
        # 5 a Team value of 100000 characters on the board card, and a builder of 100000 characters
        card = it(1, "2 Build")
        card["team"] = "x" * 100000
        self.put(self.board, [card])
        self.put(self.opts, OPTS)
        rc, out, err = self.run_main({"1": row(2, builder="stark")}, ["--options", self.opts])
        self.assertEqual(rc, 2, out + err)
        self.assertNotIn("would set", out)
        self.assertLess(len(out), 2000)
        self.put(self.board, [it(1, "2 Build")])
        rc, out, err = self.run_main({"1": row(2, builder="y" * 100000)}, ["--options", self.opts])
        self.assertEqual(rc, 2, out + err)
        self.assertNotIn("would set", out)
        self.assertLess(len(out), 2000)

    def test_an_options_file_that_is_a_list_is_not_checked_and_plans_no_team_or_release(self):
        self.put(self.board, [{"id": "PVTI_1", "type": "Issue", "status": "2 Build", "content": {"repository": REPO, "number": 1}}])
        self.put(self.opts, ["team"])
        rc, out, err = self.run_main({"1": row(2, builder="stark")}, ["--options", self.opts])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("NOT CHECKED: the --options file", out)
        self.assertNotIn("would set", out)
        self.assertNotIn("Traceback", out + err)

    def test_a_missing_options_file_is_not_checked_with_its_reason(self):
        self.put(self.board, [{"id": "PVTI_1", "type": "Issue", "status": "2 Build", "content": {"repository": REPO, "number": 1}}])
        rc, out, err = self.run_main({"1": row(2, builder="stark")}, ["--options", os.path.join(self.d.name, "none.json")])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("NOT CHECKED: the --options file", out)
        self.assertNotIn("would set", out)

    def test_a_matching_board_prints_not_checked_zero(self):
        self.put(self.board, [dict({"id": "PVTI_1", "type": "Issue", "status": "6 Released", "release": "v1.2", "team": "stark", "content": {"repository": REPO, "number": 1}})])
        self.put(self.opts, OPTS)
        rc, out, err = self.run_main({"1": row(6, builder="stark", release="v1.2")}, ["--options", self.opts])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("board_apply 2026-12-07 kv would_set=0 same=1 not_on_board=0 not_checked=0 dry-run", out)

    def test_every_not_checked_is_one_line_with_its_cause(self):
        self.put(self.board, [{"id": "PVTI_%d" % n, "type": "Issue", "status": "6 Released", "release": None, "content": {"repository": REPO, "number": n}} for n in (1, 2, 3)])
        self.put(self.opts, OPTS)
        rows = {"1": row(6, builder="nobody", release="v1.2"), "2": row(6), "3": row(9)}
        rc, out, err = self.run_main(rows, ["--options", self.opts])
        lines = [x for x in out.splitlines() if x.startswith("NOT CHECKED")]
        self.assertEqual(rc, 2)
        lines = [x for x in lines if x != ba.KV_RELEASE_NOTE]
        self.assertIn("not_checked=%d " % len(lines), out)
        self.assertEqual(len(lines), 4)
        self.assertTrue(any("'nobody'" in x for x in lines))
        self.assertTrue(any("ticket 2: the row has no builder" in x for x in lines))
        self.assertTrue(any("no release tag" in x for x in lines))
        self.assertTrue(any("KV stage 9" in x for x in lines))


class Round2(Base):
    """Fix round: the --options file is read hard, plain --kv keeps rc 0, a row with no builder and a board with no Team print clean lines."""

    def put_raw(self, text, name="o.json"):
        path = os.path.join(self.d.name, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def one_card(self, status="2 Build"):
        self.put(self.board, [{"id": "PVTI_1", "type": "Issue", "status": status, "content": {"repository": REPO, "number": 1}}])

    def assert_refused(self, path, cause):
        self.one_card()
        rc, out, err = self.run_main({"1": row(2, builder="stark")}, ["--options", path])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("NOT CHECKED: the --options file", out)
        self.assertIn(cause, out)
        self.assertNotIn("would set", out)
        self.assertNotIn("Traceback", out + err)

    def test_a_duplicate_key_in_the_options_is_not_checked(self):
        self.assert_refused(self.put_raw('{"team": {"stark": "A", "stark": "B"}}'), "duplicate key")

    def test_a_duplicate_top_level_key_is_not_checked(self):
        self.assert_refused(self.put_raw('{"team": {"stark": "A"}, "team": {"stark": "B"}}'), "duplicate key")

    def test_a_100000_deep_options_file_is_not_checked_rc_2(self):
        self.assert_refused(self.put_raw("[" * 100000), "not readable JSON")

    def test_an_options_file_over_the_size_cap_is_not_checked(self):
        self.assert_refused(self.put_raw('{"team": {"stark": "%s"}}' % ("a" * (ba.MAX_OPTIONS_BYTES + 10))), "larger than")

    def test_an_options_file_that_is_a_symlink_or_a_directory_is_not_checked(self):
        real = self.put_raw('{"team": {"stark": "A"}}', "real.json")
        link = os.path.join(self.d.name, "link.json")
        os.symlink(real, link)
        self.assert_refused(link, "not a regular file")
        self.assert_refused(self.d.name, "not a regular file")

    def test_a_good_options_file_still_plans_the_team(self):
        self.one_card()
        self.put(self.opts, OPTS)
        rc, out, err = self.run_main({"1": row(2, builder="stark")}, ["--options", self.opts])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("would set ticket 1 team '(not set)' -> 'stark'", out)
        self.assertNotIn("'None'", out)

    def test_plain_kv_with_no_options_keeps_rc_0_for_a_row_with_a_builder(self):
        self.one_card()
        rc, out, err = self.run_main({"1": row(2, builder="stark")})
        self.assertEqual(rc, 0, out + err)
        self.assertIn("would_set=0 same=1 not_on_board=0 not_checked=0 dry-run", out)

    def test_a_row_with_no_builder_prints_a_not_checked_line_when_options_are_given(self):
        self.one_card()
        self.put(self.opts, OPTS)
        rc, out, err = self.run_main({"1": row(2)}, ["--options", self.opts])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("NOT CHECKED: ticket 1: the row has no builder", out)


class Round3(unittest.TestCase):
    def test_a_foreign_card_with_the_same_number_does_not_mask_or_overwrite_the_team(self):
        issue = {"type": "Issue", "id": "PVTI_5", "content": {"number": 5, "repository": REPO}}
        pr = {"type": "PullRequest", "id": "PVTI_X", "content": {"number": 5, "repository": REPO}, "team": "stark"}
        other = {"type": "Issue", "id": "PVTI_Y", "content": {"number": 5, "repository": "x/y"}, "team": "stark"}
        for items in ([issue, pr], [pr, issue], [issue, other], [other, issue]):
            self.assertEqual(ba.item_teams(items), {}, items)
            out = ba.kv_plan({"5": row(2, builder="stark")}, board(**{"5": ("2 Build", None)}), ba.item_ids(items), OPTS, ba.item_teams(items))
            self.assertEqual([o["field"] for o in out["orders"]], ["team"], items)
        own = dict(issue, team="friday")
        self.assertEqual(ba.item_teams([pr, own]), {"5": "friday"})

    def test_an_empty_or_overlong_option_id_plans_no_order_and_is_named(self):
        rows = {"1": row(2, builder="stark"), "2": row(6, builder="friday", release="v1.2")}
        b = {"1": {"status": "2 Build", "release": None}, "2": {"status": "6 Merged", "release": None}}
        for bad in ("", "x" * (ba.MAX_TEXT + 1)):
            o = {"team": {"stark": bad, "friday": "OPT_FRIDAY"}, "release": {"v1.2": bad}}
            out = ba.kv_plan(rows, b, ids(1, 2), o, {})
            self.assertEqual([(x["ticket"], x["field"]) for x in out["orders"] if x["field"] != "status"], [("2", "team")])
            self.assertEqual(len([l for l in out["not_checked"] if "option id" in l]), 2, out["not_checked"])


if __name__ == "__main__":
    unittest.main()
