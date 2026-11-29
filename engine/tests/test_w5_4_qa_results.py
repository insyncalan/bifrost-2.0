"""W5-4: the mapper (D6), the wiring script (D7) and the results reader (D8) of the script checks of QA. One functional test per box plus the bad inputs."""
import json
import os
import tempfile
import unittest

from bifrost import qa
from bifrost import qa_results as q

H = "a" * 40
AT = "2026-11-28T17:00:00+04:00"
NOW = 1795971600 + 3600 * 30                                   # well after AT
OK_SCOPE = {"ok": True, "ticket": "1712", "changed": ["a.py"], "extra": []}
EXTRA_SCOPE = {"ok": False, "ticket": "1712", "changed": ["a.py", "b.py"], "extra": ["b.py"]}
OK_HON = {"ok": True, "files": ["tests/test_x.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}
BAD_HON = dict(OK_HON, ok=False, deleted=["tests/test_x.py: T.test_b"])


def res(check, code, out, ticket="1712"):
    return q.result(check, code, out, ticket, H, 1, AT)


class Mapper(unittest.TestCase):
    def test_pass_and_fail_of_both_checks(self):
        self.assertEqual(res("scope", 0, OK_SCOPE)["result"], "pass")
        self.assertEqual(res("test_honesty", 0, OK_HON)["result"], "pass")
        self.assertEqual(res("test_honesty", 1, BAD_HON)["result"], "fail")
        self.assertEqual(res("scope", 1, dict(EXTRA_SCOPE, extra=[]))["result"], "fail")

    def test_scope_extras_pass_and_carry_extra_files_so_the_read_is_required(self):
        line = res("scope", 1, EXTRA_SCOPE)
        self.assertEqual((line["result"], line["extra_files"], q.read_required(line)), ("pass", ["b.py"], True))
        self.assertFalse(q.read_required(res("scope", 0, OK_SCOPE)))

    def test_anything_unreadable_or_disagreeing_is_not_checked_never_a_pass(self):
        for code, out in ((2, OK_HON), (0, "not json"), (0, {"no": "ok"}), (1, OK_HON), (0, BAD_HON), (True, OK_HON), (0, dict(OK_HON, deleted="x")), (7, OK_HON)):
            self.assertEqual(res("test_honesty", code, out)["result"], "not checked", (code, out))
        self.assertEqual(res("scope", 0, dict(OK_SCOPE, ticket="9999"))["result"], "not checked")

    def test_bad_ticket_head_run_or_time_gives_no_line_and_an_unknown_check_raises(self):
        self.assertIsNone(q.result("scope", 0, OK_SCOPE, "", H, 1, AT))
        self.assertIsNone(q.result("scope", 0, OK_SCOPE, "1712", "short", 1, AT))
        self.assertIsNone(q.result("scope", 0, OK_SCOPE, "1712", H, True, AT))
        self.assertIsNone(q.result("scope", 0, OK_SCOPE, "1712", H, 1, "yesterday"))
        with self.assertRaises(ValueError):
            q.result("ci", 0, OK_SCOPE, "1712", H, 1, AT)


def read(path):
    with open(path) as fh:
        return fh.read()


class Wiring(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.orders = [{"ticket": "1712", "head": H, "check": "scope"}, {"ticket": "1712", "head": H, "check": "test_honesty"}]

    def runner(self, o):
        return (0, OK_SCOPE) if o["check"] == "scope" else (1, BAD_HON)

    def lines(self):
        return {os.path.basename(p): json.loads(read(p)) for p in q.run_checks(self.orders, self.runner, self.dir.name, 1, AT)}

    def test_one_file_per_order_with_the_mapped_result(self):
        got = self.lines()
        self.assertEqual(sorted(got), [f"1712-{H}-scope.json", f"1712-{H}-test_honesty.json"])
        self.assertEqual([got[f"1712-{H}-scope.json"]["result"], got[f"1712-{H}-test_honesty.json"]["result"]], ["pass", "fail"])

    def test_the_same_orders_again_change_nothing(self):
        self.lines()
        before = {f: read(os.path.join(self.dir.name, f)) for f in os.listdir(self.dir.name)}
        q.run_checks(self.orders, lambda o: (0, OK_HON), self.dir.name, 2, AT)
        self.assertEqual(before, {f: read(os.path.join(self.dir.name, f)) for f in os.listdir(self.dir.name)})

    def test_a_runner_that_raises_gives_a_not_checked_line(self):
        def boom(o):
            raise TimeoutError("slow")
        paths = q.run_checks(self.orders[:1], boom, self.dir.name, 1, AT)
        self.assertEqual(json.loads(read(paths[0]))["result"], "not checked")

    def test_a_bad_order_is_refused_before_anything_is_written(self):
        for bad in ({"ticket": "1712", "head": H, "check": "ci"}, {"ticket": "1712", "head": "short", "check": "scope"}, {"ticket": "", "head": H, "check": "scope"}):
            with self.assertRaises(ValueError):
                q.run_checks(self.orders + [bad], self.runner, self.dir.name, 1, AT)
        self.assertEqual(os.listdir(self.dir.name), [])


class Reader(unittest.TestCase):
    good = res("scope", 0, OK_SCOPE)

    def test_a_script_check_result_is_taken_in(self):
        self.assertEqual(q.take_in(self.good, NOW), (True, self.good))

    def test_every_other_line_is_refused_so_qa_passed_cannot_be_forged(self):
        for bad in (dict(self.good, check="ci"), dict(self.good, check="read"), dict(self.good, check="mac"), dict(self.good, head="short"), dict(self.good, ticket=""),
                    dict(self.good, result="ok"), dict(self.good, run_id=True), dict(self.good, finished_at="2099-01-01T00:00:00+00:00"), dict(self.good, finished_at=None), "line", None):
            self.assertFalse(q.take_in(bad, NOW)[0], bad)


class Extras(unittest.TestCase):
    """D6: QA_PASSED is impossible with extra files and no read."""
    need = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}

    def by_head(self, scope_line, read=None):
        rows = [dict(scope_line, check="scope"), res("test_honesty", 0, OK_HON), dict(res("scope", 0, OK_SCOPE), check="ci")]
        rows[2]["check"] = "ci"
        if read:
            rows.append({"check": "read", "head": H, "result": "pass", "run_id": 1, "finished_at": AT})
        return qa.latest(rows)

    def test_extras_with_no_read_is_no_pass_and_with_a_read_pass_is(self):
        line = res("scope", 1, EXTRA_SCOPE)
        need = q.need_with_extras(self.need, [line])
        self.assertTrue(need["read"])
        self.assertIsNone(qa.verdict(need, self.by_head(line), H))
        self.assertEqual(qa.verdict(need, self.by_head(line, read=True), H), "QA_PASSED")

    def test_no_extras_leave_the_need_alone_and_the_input_is_not_changed(self):
        line = res("scope", 0, OK_SCOPE)
        self.assertEqual(q.need_with_extras(self.need, [line]), self.need)
        q.need_with_extras(self.need, [res("scope", 1, EXTRA_SCOPE)])
        self.assertFalse(self.need["read"])

    def test_a_fail_or_not_checked_scope_line_is_not_hidden_by_this(self):
        for line in (res("scope", 2, None), res("scope", 1, dict(EXTRA_SCOPE, extra=[]))):
            self.assertEqual(q.need_with_extras(self.need, [line]), self.need)

    def test_a_need_that_is_not_a_dict_is_refused(self):
        with self.assertRaises(ValueError):
            q.need_with_extras(None, [])


class Wired(unittest.TestCase):
    """D6 on the real verdict paths: qa_glue.verdict_event and tools/qa_submit.py (the two callers of qa.verdict). Extra files and no read never give QA_PASSED."""
    NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}

    def rows(self, scope_out, scope_code, read=False):
        rows = [res("scope", scope_code, scope_out), res("test_honesty", 0, OK_HON), dict(res("scope", 0, OK_SCOPE), check="ci")]
        if read:
            rows.append({"check": "read", "head": H, "result": "pass", "run_id": 1, "finished_at": AT})
        return rows

    def test_the_glue_verdict_waits_for_the_read_when_a_scope_line_has_extra_files(self):
        from bifrost import qa_glue
        self.assertIsNone(qa_glue.verdict_event(self.NEED, self.rows(EXTRA_SCOPE, 1), H, "1712"))
        self.assertEqual(qa_glue.verdict_event(self.NEED, self.rows(EXTRA_SCOPE, 1, read=True), H, "1712")["type"], "QA_PASSED")
        self.assertEqual(qa_glue.verdict_event(self.NEED, self.rows(OK_SCOPE, 0), H, "1712")["type"], "QA_PASSED")

    def test_the_ledger_step_waits_for_the_read_when_a_scope_line_has_extra_files(self):
        import shutil
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
        import qa_submit
        from bifrost import db, ledger
        for out, code, read, want in ((EXTRA_SCOPE, 1, False, None), (EXTRA_SCOPE, 1, True, "QA_PASSED"), (OK_SCOPE, 0, False, "QA_PASSED")):
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d)
            path = os.path.join(d, "l.db")
            con = db.migrate(db.connect(path))
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"},
                                   {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": H}), 1):
                self.assertEqual(ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": "s%d" % i, "event": e, "actor": "dume", "role": "Dum-E", "ts": i})["status"], "accepted")
            con.close()
            lines = [dict(r, finished_at=1700000100) for r in self.rows(out, code, read)]
            got = qa_submit.run(path, {"ticket": "T1", "need": self.NEED, "lines": lines}, apply=True, now=2000)
            self.assertEqual((got["verdict"], got["refused"]), (want, []), (out, read))


if __name__ == "__main__":
    unittest.main()
