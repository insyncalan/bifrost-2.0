"""Fix plan row N1 (read_tick): a facts file for a ticket with no KV row is skipped and COUNTED (`no KV row: skipped <n>`), never NOT CHECKED, never exit 2. A row that exists with an unreadable facts file, or a KV read that fails, is still NOT CHECKED (exit 2). Fake bucket and tmp dirs only; the harness of test_g11_read_tick."""
import os
import unittest

import test_g11_read_tick as base
from test_g11_read_tick import cli, facts, row

COUNT = "no KV row: skipped %d"


class StaleFolder(base.Base):
    def stale(self, n, start=1000):
        return [self.file({str(t): facts(str(t))}, "%d-aaaaaaaa.json" % t) for t in range(start, start + n)]

    def test_284_stale_files_with_no_kv_row_give_zero_not_checked_and_rc_0(self):
        k = self.kvl({})
        out, rc = cli.run(k, self.stale(284), apply=False)
        self.assertEqual((rc, out), (0, [COUNT % 284]))
        self.assertFalse(any("NOT CHECKED" in x for x in out))

    def test_the_count_is_exact_beside_a_live_row_which_is_still_read(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, self.stale(3) + [self.file({"7": facts()})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, ["7"]), out)
        self.assertEqual([x for x in out if x.startswith("no KV row")], [COUNT % 3])
        self.assertFalse(any("NOT CHECKED" in x for x in out), out)

    def test_no_count_line_when_every_row_exists(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": facts()})], apply=False)
        self.assertEqual(rc, 0, out)
        self.assertFalse(any("no KV row" in x for x in out), out)

    def test_a_file_with_two_tickets_counts_each_missing_one(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"5": facts("5"), "6": facts("6"), "7": facts()})], apply=False)
        self.assertEqual(rc, 0, out)
        self.assertEqual([x for x in out if x.startswith("no KV row")], [COUNT % 2])

    def test_a_missing_row_with_junk_facts_is_counted_not_a_crash(self):
        k = self.kvl({})
        for junk in ("null", "[]", "true", "NaN", '"x"', "1e999"):
            out, rc = cli.run(k, [self.file('{"5": %s}' % junk, "5-aaaaaaaa.json")], apply=False)
            self.assertEqual((rc, out), (0, [COUNT % 1]), junk)

    def test_odd_ticket_keys_with_no_row_are_counted(self):
        k = self.kvl({})
        for key in ("", " ", "../x", "9" * 5000, "é", "0"):
            out, rc = cli.run(k, [self.file({key: facts("5")}, "5-aaaaaaaa.json")], apply=False)
            self.assertEqual((rc, out), (0, [COUNT % 1]), key[:20])


class FailClosed(base.Base):
    def stale_ok(self):
        return self.file({"5": facts("5")}, "5-aaaaaaaa.json")

    def test_an_unreadable_file_is_still_not_checked_rc_2_beside_stale_files(self):
        k = self.kvl({"7": row()})
        d = self.tmp.name
        os.symlink(os.path.join(d, "gone"), os.path.join(d, "6-aaaaaaaa.json"))
        traps = {"empty": self.file("", "e-aaaaaaaa.json"), "badjson": self.file("{no", "b-aaaaaaaa.json"),
                 "list": self.file("[1]", "l-aaaaaaaa.json"), "emptyobj": self.file("{}", "o-aaaaaaaa.json"),
                 "dir": os.path.join(d, "dd"), "deep": self.file("[" * 100000, "d-aaaaaaaa.json"),
                 "deepobj": self.file('{"7":' + '{"a":' * 100000, "p-aaaaaaaa.json"),
                 "dangling symlink": os.path.join(d, "6-aaaaaaaa.json")}
        os.mkdir(traps["dir"])
        for name, p in traps.items():
            out, rc = cli.run(k, [self.stale_ok(), p, self.file({"7": facts()}, "7-aaaaaaaa.json")], apply=False)
            self.assertEqual(rc, 2, (name, out))
            self.assertTrue(any("NOT CHECKED: facts file" in x or "facts file is not" in x for x in out), (name, out))
            self.assertIn(COUNT % 1, out, name)      # the rest went on
            self.assertTrue(any(x.startswith("entry ") for x in out), (name, out))      # the live row was still read

    def test_an_existing_row_with_non_object_facts_is_still_not_checked(self):
        k = self.kvl({"7": row()})
        for junk in ("null", "[]", "true", "NaN", '"x"'):
            out, rc = cli.run(k, [self.file('{"7": %s}' % junk, "7-aaaaaaaa.json")], apply=True)
            self.assertEqual(rc, 2, (junk, out))
            self.assertEqual(k.bucket.updates, [], junk)

    def test_a_kv_read_that_raises_is_not_counted_as_no_row(self):
        k = self.kvl({"7": row()})

        def get(t):
            raise OSError("down")
        k.get = get
        out, rc = cli.run(k, [self.file({"7": facts()})], apply=False)
        self.assertEqual(rc, 2, out)
        self.assertTrue(any("NOT CHECKED: KV read: OSError" in x for x in out), out)
        self.assertFalse(any("no KV row" in x for x in out), out)

    def test_a_row_that_exists_but_is_unreadable_never_passes_as_a_count(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file("{no", "7-aaaaaaaa.json")], apply=True)
        self.assertEqual(rc, 2, out)
        self.assertFalse(any(x.startswith("no KV row") for x in out), out)

    def test_exact_head_binding_is_kept_for_a_live_row(self):
        k = self.kvl({"7": row(), "5": row()})
        wrong = facts("7", head8="b" * 8, head_sha="b" * 40)
        out, rc = cli.run(k, [self.file({"7": wrong}, "7-bbbbbbbb.json"), self.file({"9": facts("9")}, "9-aaaaaaaa.json")], apply=True)
        self.assertEqual(k.bucket.updates, [], out)      # a read for another head writes nothing
        self.assertIn(COUNT % 1, out)


class Cli(base.Base):
    def test_main_on_a_stale_folder_exits_0_with_the_count(self):
        import contextlib
        import io
        from unittest import mock
        d = os.path.join(self.tmp.name, "gh-facts")
        os.mkdir(d)
        for t in range(40):
            open(os.path.join(d, "%d-aaaaaaaa.json" % t), "w").write('{"%d": %s}' % (t, __import__("json").dumps(facts(str(t)))))
        k = self.kvl({})
        buf = io.StringIO()
        with mock.patch.object(cli.kv_ledger, "cli_open", return_value=k), mock.patch.object(cli.kv_ledger, "refuse_cli", return_value=None), \
                contextlib.redirect_stdout(buf):
            rc = cli.main(["--kv", "--facts-dir", d])
        self.assertEqual((rc, buf.getvalue().strip()), (0, COUNT % 40))


if __name__ == "__main__":
    unittest.main()
