"""P3 (row 1817, plan C7e): the read and by-eye result lines of a QA run, made from the reader's READ record on the exact head. Pure, shadow first: nothing is written unless live is exactly True.
The lines are the ones ledger.py's QA_CHECK_RESULT takes ({check, ticket, head, result, run_id, finished_at in whole seconds}); the reader's rule is queue_label.should_label's.
LIMIT: records are handed in; how READ comments reach the engine is not tested here. qa_results.take_in stays closed to read and by_eye lines (checked in Closed)."""
import unittest

from bifrost import qa_reads, qa_results

HEAD = "a" * 40
S8 = "a" * 8


def rd(verdict, reader, id, ts, sha8=S8):
    return {"sha8": sha8, "verdict": verdict, "reader": reader, "id": id, "ts": ts}


def ok(reader, id, ts, sha8=S8):
    return {"sha8": sha8, "reader": reader, "id": id, "ts": ts}


NEED = {"test_honesty": True, "scope": True, "ci": True, "read": True, "by_eye": True}


class Read(unittest.TestCase):
    def test_an_approve_on_the_head_by_another_reader_is_a_pass(self):
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parker", 501, 2000)], "Cap")
        self.assertEqual(r["line"], {"check": "read", "ticket": "1", "head": HEAD, "result": "pass", "run_id": 501, "finished_at": 2000})
        self.assertEqual(r["listed"], [])

    def test_a_later_changes_is_a_fail(self):
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parker", 501, 2000), rd("CHANGES", "Romanoff", 502, 2100)], "Cap")
        self.assertEqual((r["line"]["result"], r["line"]["run_id"], r["line"]["finished_at"]), ("fail", 502, 2100))
        again = qa_reads.read_line("1", HEAD, [rd("CHANGES", "Romanoff", 502, 2100), rd("APPROVE", "Parker", 503, 2200)], "Cap")
        self.assertEqual(again["line"]["result"], "pass")                                    # an APPROVE after the CHANGES wins

    def test_the_authors_own_approve_and_no_read_are_never_a_pass(self):
        self.assertIsNone(qa_reads.read_line("1", HEAD, [], "Cap")["line"])                  # no read: no line
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "Cap", 501, 2000)], "Cap")
        self.assertEqual((r["line"]["result"], r["line"]["run_id"]), ("not checked", 501))   # only the author's APPROVE: not checked

    def test_a_read_of_another_head_is_ignored(self):
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parker", 501, 2000, sha8="b" * 8)], "Cap")
        self.assertEqual((r["line"], r["listed"]), (None, []))
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parker", 501, 2000, sha8="b" * 8), rd("APPROVE", "Parker", 502, 2100)], "Cap")
        self.assertEqual(r["line"]["run_id"], 502)

    def test_a_record_missing_id_time_or_reader_is_listed_and_not_counted(self):
        bad = [rd("APPROVE", "Parker", None, 2000), rd("APPROVE", "Parker", 5, None), rd("APPROVE", "", 6, 2000), rd("APPROVE", "Parker", 7, 20.5), rd("APPROVE", "Parker", True, 2000)]
        r = qa_reads.read_line("1", HEAD, bad, "Cap")
        self.assertIsNone(r["line"])                                                         # 0 counted
        self.assertEqual(len(r["listed"]), 5)
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parker", None, 2000), rd("APPROVE", "Parker", 8, 2100)], "Cap")
        self.assertEqual((r["line"]["run_id"], len(r["listed"])), (8, 1))                    # 1 listed, the good one counted

    def test_a_missing_author_or_unread_records_are_not_checked_never_a_pass(self):
        """READ 553 (Wanda 05:41): no author must not make every reader 'other'; reads None is not 'no read'."""
        a = [rd("APPROVE", "Cap", 501, 2000)]
        o = [ok("Cap", 71, 3000)]
        for author in (None, "", "  ", 5, ["Cap"]):
            with self.assertRaises(ValueError, msg=repr(author)):
                qa_reads.read_line("1", HEAD, a, author)
            with self.assertRaises(ValueError, msg=repr(author)):
                qa_reads.by_eye_line("1", HEAD, o, author)
        for bad in (None, "x", {}, 5):
            with self.assertRaises(ValueError):
                qa_reads.read_line("1", HEAD, bad, "Cap")
            with self.assertRaises(ValueError):
                qa_reads.by_eye_line("1", HEAD, bad, "Cap")
        self.assertIsNone(qa_reads.read_line("1", HEAD, [], "Cap")["line"])                   # [] was read: no record, no line

    def test_a_head_that_is_not_a_full_sha_is_refused(self):
        with self.assertRaises(ValueError):
            qa_reads.read_line("1", "abc", [], "Cap")


class Name(unittest.TestCase):
    """Row 1824 (Jarvis 16:04): the reader is a name, compared case-insensitive and whole-word with the owner; no name is not checked."""

    def test_a_different_name_is_a_pass(self):
        self.assertEqual(qa_reads.read_line("1", HEAD, [rd("APPROVE", "Hawkeye", 501, 2000)], "Parker")["line"]["result"], "pass")

    def test_the_owner_name_is_not_a_pass_and_says_why(self):
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", "PARKER", 501, 2000)], "parker")
        self.assertEqual(r["line"]["result"], "not checked")
        self.assertIn("equals the owner", r["reason"])

    def test_no_name_is_not_checked_with_the_reason(self):
        r = qa_reads.read_line("1", HEAD, [rd("APPROVE", None, 501, 2000)], "Parker")
        self.assertIsNone(r["line"])
        self.assertIn("no name", r["reason"])
        self.assertEqual(len(r["listed"]), 1)

    def test_whole_word_only(self):
        self.assertEqual(qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parkerson", 501, 2000)], "Parker")["line"]["result"], "pass")
        self.assertTrue(qa_reads.same_name("Parker", "parker"))
        self.assertFalse(qa_reads.same_name("Parkerson", "Parker"))

    def test_changes_without_a_name_still_fails(self):
        self.assertEqual(qa_reads.read_line("1", HEAD, [rd("CHANGES", None, 501, 2000)], "Parker")["line"]["result"], "fail")

    def test_by_eye_owner_case_insensitive(self):
        self.assertEqual(qa_reads.by_eye_line("1", HEAD, [ok("PARKER", 71, 3000)], "parker")["line"]["result"], "not checked")


class ByEye(unittest.TestCase):
    def test_a_by_eye_ok_on_the_head_is_a_pass_and_none_gives_no_line(self):
        r = qa_reads.by_eye_line("1", HEAD, [ok("Banner", 71, 3000)], "Cap")
        self.assertEqual(r["line"], {"check": "by_eye", "ticket": "1", "head": HEAD, "result": "pass", "run_id": 71, "finished_at": 3000})
        self.assertIsNone(qa_reads.by_eye_line("1", HEAD, [], "Cap")["line"])
        self.assertIsNone(qa_reads.by_eye_line("1", HEAD, [ok("Banner", 71, 3000, sha8="c" * 8)], "Cap")["line"])
        self.assertEqual(qa_reads.by_eye_line("1", HEAD, [ok("Cap", 72, 3100)], "Cap")["line"]["result"], "not checked")      # the author's own OK is no pass
        self.assertEqual(len(qa_reads.by_eye_line("1", HEAD, [ok("Banner", None, 3000)], "Cap")["listed"]), 1)


def facts(**kw):
    base = {"head": HEAD, "need": dict(NEED), "reads": [rd("APPROVE", "Parker", 501, 2000)], "oks": [ok("Banner", 71, 3000)], "author": "Cap"}
    base.update(kw)
    return base


class Drive(unittest.TestCase):
    def test_only_needed_checks_get_a_line(self):
        rep = qa_reads.drive_reads(["1"], lambda t: facts(need=dict(NEED, by_eye=False)))
        self.assertEqual([x["check"] for x in rep["items"][0]["lines"]], ["read"])
        rep = qa_reads.drive_reads(["1"], lambda t: facts(need=dict(NEED, read=False, by_eye=False)))
        self.assertEqual(rep["items"][0]["lines"], [])                                       # nothing needed: nothing made
        rep = qa_reads.drive_reads(["1"], lambda t: facts(need=dict(NEED, read=False)))
        self.assertEqual([x["check"] for x in rep["items"][0]["lines"]], ["by_eye"])

    def test_shadow_live_and_unread_facts(self):
        wrote = []
        rep = qa_reads.drive_reads(["1"], lambda t: facts(), write=lambda t, lines: wrote.append((t, lines)))
        self.assertTrue(rep["shadow"])
        self.assertEqual((wrote, rep["writes"]), ([], []))                                   # shadow writes nothing
        for live in (False, "yes", 1, None):
            qa_reads.drive_reads(["1"], lambda t: facts(), live=live, write=lambda t, lines: wrote.append(t))
        self.assertEqual(wrote, [])                                                          # live is exactly True
        with self.assertRaises(qa_reads.DriverError):
            qa_reads.drive_reads(["1"], lambda t: facts(), live=True)                        # live with no writer is refused
        with self.assertRaises(qa_reads.DriverError):
            qa_reads.drive_reads(["1"], lambda t: facts(), live=True, write="no")
        rep = qa_reads.drive_reads(["1"], lambda t: facts(), live=True, write=lambda t, lines: wrote.append((t, lines)))
        self.assertEqual((rep["writes"], [c["check"] for c in wrote[0][1]]), (["1"], ["read", "by_eye"]))
        # a failing write is listed and the others are still written
        done = []

        def flaky(t, lines):
            if t == "1":
                raise RuntimeError("disk")
            done.append(t)
        rep = qa_reads.drive_reads(["1", "2"], lambda t: facts(), live=True, write=flaky)
        self.assertEqual((done, rep["writes"]), (["2"], ["2"]))
        self.assertEqual([(n["ticket"], "write" in n["why"] and "disk" in n["why"]) for n in rep["not_checked"]], [("1", True)])
        # no author, or reads/oks not read: not checked, no line, never a pass (READ 553)
        for bad in (facts(author=None), facts(author=""), facts(reads=None), facts(oks=None)):
            rep = qa_reads.drive_reads(["1"], lambda t, b=bad: b)
            self.assertEqual((rep["items"][0]["result"], rep["items"][0]["lines"], [n["ticket"] for n in rep["not_checked"]]), ("not checked", [], ["1"]))
        rep = qa_reads.drive_reads(["1"], lambda t: facts(author=None, need=dict(NEED, read=False, by_eye=False)))
        self.assertEqual(rep["items"][0]["lines"], [])                                       # nothing needed: the author is not asked for
        # facts not read: not checked, never a pass, never a line
        rep = qa_reads.drive_reads(["1", "2", "3"], lambda t: None if t == "1" else (_ for _ in ()).throw(RuntimeError("x")) if t == "2" else facts(need="bad"))
        self.assertEqual([n["ticket"] for n in rep["not_checked"]], ["1", "2", "3"])
        self.assertTrue(all(i["result"] == "not checked" and i["lines"] == [] for i in rep["items"]))


class Closed(unittest.TestCase):
    def test_take_in_stays_closed_to_read_and_by_eye_lines(self):
        for line in (qa_reads.read_line("1", HEAD, [rd("APPROVE", "Parker", 501, 2000)], "Cap")["line"], qa_reads.by_eye_line("1", HEAD, [ok("Banner", 71, 3000)], "Cap")["line"]):
            self.assertFalse(qa_results.take_in(line, 4000)[0])


if __name__ == "__main__":
    unittest.main()
