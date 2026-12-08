"""Row 2213 (Bifrost 2.0 defect, fix plan N1): tools/read_tick.py skips and COUNTS a facts entry for a ticket with no KV row (`T: skipped: no KV row` per ticket, `no KV row: skipped N` once), exit code unchanged by it. A row that exists with an unreadable file, or a failed KV read, is still NOT CHECKED (rc 2). Fake bucket and tmp dirs only; never the live folder or the live KV. Harness: test_g11_read_tick."""
import json
import os
import sys
import unittest
from unittest import mock

import test_g11_read_tick as base
from test_g11_read_tick import H8, HEAD, cli, comment, facts, row

COUNT = "no KV row: skipped %d"
SKIP = "%s: skipped: no KV row"


def stale(t):
    return {str(t): facts(str(t))}


class Defect2213(base.Base):
    def stale_files(self, n, start=1000):
        return [self.file(stale(t), "%d-aaaaaaaa.json" % t) for t in range(start, start + n)]

    def test_a_fact_with_no_kv_row_is_skipped_and_counted_rc_0(self):
        for rows in ({}, {"1000": None}):      # no key, and a stored row of None
            k = self.kvl({})
            if rows:
                k.get = lambda t: (None, 1)
            out, rc = cli.run(k, self.stale_files(3), apply=True)
            self.assertEqual(rc, 0, out)
            self.assertEqual(out, [SKIP % t for t in (1000, 1001, 1002)] + [COUNT % 3])
            self.assertEqual(k.bucket.updates, [])
            self.assertFalse(any("NOT CHECKED" in x for x in out))

    def test_an_unreadable_file_or_kv_error_still_gives_rc_2(self):
        d = self.tmp.name
        os.symlink(os.path.join(d, "loop"), os.path.join(d, "loop"))      # a symlink loop
        os.mkdir(os.path.join(d, "adir"))
        traps = {"bad json": self.file("{no", "b-aaaaaaaa.json"), "list": self.file("[1]", "l-aaaaaaaa.json"),
                 "empty object": self.file("{}", "o-aaaaaaaa.json"), "directory": os.path.join(d, "adir"),
                 "symlink loop": os.path.join(d, "loop"), "empty file": self.file("", "e-aaaaaaaa.json"),
                 "dangling symlink": (os.symlink(os.path.join(d, "gone"), os.path.join(d, "g")), os.path.join(d, "g"))[1]}
        k = self.kvl({"7": row()})
        for name, p in traps.items():
            out, rc = cli.run(k, [p, self.file({"7": facts()}, "7-aaaaaaaa.json")], apply=False)
            self.assertEqual(rc, 2, (name, out))
            self.assertTrue(any("NOT CHECKED: facts file" in x for x in out), (name, out))
            self.assertTrue(any(x.startswith("entry ") for x in out), (name, out))      # the rest went on

        def boom(t):
            raise OSError("down")
        k.get = boom
        out, rc = cli.run(k, [self.file({"7": facts()}, "7-aaaaaaaa.json")], apply=False)
        self.assertEqual(rc, 2, out)
        self.assertIn("7: NOT CHECKED: KV read: OSError", out)
        self.assertFalse(any("no KV row" in x for x in out), out)

    def test_a_json_nested_past_the_recursion_limit_is_not_checked_rc_2(self):      # RecursionError in load(): beyond the ticket text, kept because a stale folder may hold one such file; fails closed
        k = self.kvl({"7": row()})
        for name, text in (("deep list", "[" * 100000), ("deep object", '{"7":' + '{"a":' * 100000)):
            out, rc = cli.run(k, [self.file(text, "d-aaaaaaaa.json")], apply=False)
            self.assertEqual(rc, 2, (name, out))
            self.assertEqual(len(out), 1, (name, out))      # the error name depends on the python version (RecursionError or JSONDecodeError): any one named error is a NOT CHECKED line
            self.assertRegex(out[0], r"^d-aaaaaaaa\.json: NOT CHECKED: facts file: [A-Za-z]+Error$", (name, out))

    def test_a_mixed_folder_handles_existing_rows_and_skips_the_rest(self):
        for apply in (False, True):
            k = self.kvl({"7": row(), "8": row(), "9": row()})
            files = [self.file({t: facts(t)}, "%s-aaaaaaaa.json" % t) for t in ("7", "8", "9")] + self.stale_files(4)
            out, rc = cli.run(k, files, apply=apply)
            self.assertEqual(rc, 0, out)
            self.assertEqual([x for x in out if "skipped: no KV row" in x], [SKIP % t for t in range(1000, 1004)])
            self.assertEqual([x for x in out if x.startswith("no KV row")], [COUNT % 4])
            if apply:
                self.assertEqual(sorted(k.bucket.updates), ["7", "8", "9"])
                self.assertEqual(k.bucket.row("8")["read_record"]["verdict"], "APPROVE")
            else:
                self.assertEqual(len([x for x in out if x.startswith("entry ")]), 3)
                self.assertEqual(k.bucket.updates, [])

    def test_a_failed_write_keeps_the_old_read_record(self):
        old = {"sha8": "0" * 8, "head": "0" * 40, "verdict": "APPROVE", "by": "Old", "commenter": "Old", "at": 1}
        k = self.kvl({"7": row(read_record=old), "8": row()})
        got = []
        k.bucket.before_update = lambda key: (got.append(key), (_ for _ in ()).throw(RuntimeError("write down")))[1]
        out, rc = cli.run(k, self.stale_files(1) + [self.file({"7": facts()}, "7-aaaaaaaa.json")], apply=True)
        self.assertIn(rc, (1, 2), out)
        self.assertEqual(k.bucket.row("7")["read_record"], old)
        self.assertEqual(k.bucket.updates, [])
        self.assertNotIn("1000", got)      # the skipped ticket is never written or retried
        self.assertEqual(k.bucket.row("8").get("read_record"), None)
        self.assertIn(COUNT % 1, out)

    def test_hostile_ticket_keys_never_crash_or_write(self):
        k = self.kvl({"7": row()})
        seen = []
        real = k.get
        k.get = lambda t: (seen.append(t), real(t))[1]
        keys = ["", "a/b", "a\nb", "9" * 5000, "+5", "-5", "../7", "7 ", "٣"]
        for key in keys:
            out, rc = cli.run(k, [self.file({key: facts("5")}, "5-aaaaaaaa.json")], apply=True)
            self.assertEqual(rc, 2, (key[:20], out))
            self.assertTrue(any("NOT CHECKED: ticket key" in x for x in out), (key[:20], out))
        for junk in ("null", "[]", "true", "NaN", '"x"', "1e999", "5"):      # a value that is not an object, on a row that exists and on one that does not
            for t in ("7", "5"):
                out, rc = cli.run(k, [self.file('{"%s": %s}' % (t, junk), "5-aaaaaaaa.json")], apply=True)
                self.assertEqual(rc, 2 if t == "7" else 0, (t, junk, out))
        self.assertEqual(seen.count("") + sum(1 for s in seen if s in keys), 0, seen)      # no hostile key reached kvl.get
        self.assertEqual(k.bucket.updates, [])

    def test_the_other_existing_skips_are_unchanged(self):
        k = self.kvl({"1": row(stage=1), "2": row(stage=5, gh_state=dict(head_sha=HEAD, pr_state="merged")), "3": row()})
        merged_unread = facts("2", reads="x", not_checked=["reads"])
        out, rc = cli.run(k, [self.file({"1": facts("1")}, "1-aaaaaaaa.json"), self.file({"2": merged_unread}, "2-aaaaaaaa.json")], apply=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("1: skipped: KV stage 1 is not 2 to 6", out)
        self.assertIn("merged: not read 1", out)
        self.assertFalse(any("no KV row" in x for x in out), out)
        # superseded head: the older file of the same ticket for a head other than the row's
        new = facts("3", read_at="2020-01-01T00:20:00Z")
        old = facts("3", head8="b" * 8, head_sha="b" * 40)
        out, rc = cli.run(k, [self.file({"3": old}, "3-bbbbbbbb.json"), self.file({"3": new}, "3-aaaaaaaa.json")], apply=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("3: skipped: facts file for head %s is older than the file for head %s" % ("b" * 8, H8), out)
        self.assertFalse(any("no KV row" in x for x in out), out)

    def test_the_284_stale_files_case_gives_rc_0(self):
        k = self.kvl({})
        out, rc = cli.run(k, self.stale_files(284), apply=False)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len([x for x in out if "NOT CHECKED: no KV row" in x]), 0)
        self.assertEqual([x for x in out if x.startswith("no KV row")], [COUNT % 284])
        self.assertEqual(len([x for x in out if "skipped: no KV row" in x]), 284)
        bad = self.file("{no", "bad-aaaaaaaa.json")      # one unreadable file in the same folder still gives rc 2
        out, rc = cli.run(k, self.stale_files(284) + [bad], apply=False)
        self.assertEqual(rc, 2, out)
        self.assertIn(COUNT % 284, out)
        self.assertIn("bad-aaaaaaaa.json: NOT CHECKED: facts file: JSONDecodeError", out)


if __name__ == "__main__":
    unittest.main()
