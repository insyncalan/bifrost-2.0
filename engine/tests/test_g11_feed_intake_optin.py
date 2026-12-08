"""Row 1945: the live ticket intake of feed_events --kv --apply is OPT-IN (BIFROST_FEED_INTAKE_LIVE=1), caps the creates of one run (--max-creates) and cleans the stored title.
Same fakes as test_g11_feed_intake (recording guard, stub KVLedger, fake events.list, fake Dum-E send); this file sets the variable itself, whatever the helper of the other file does."""
import inspect
import json
import os
import re
import sys
import unittest
from unittest import mock

import test_g11_feed_intake as base
from test_g11_feed_intake import opened, doc_reply
from bifrost import kv_intake
import feed_events as fe

CLOSING = re.compile(r"^intake: created=(\d+) deferred=(\d+) not_checked=(\d+)$", re.M)
DRY_LINE = "intake: live switch not set, dry"


def quiet(err):
    """stderr without ResourceWarning lines (an unclosed event loop of the shared stub is collected at a random moment)."""
    return "\n".join(l for l in err.splitlines() if "ResourceWarning" not in l)


def rd_text(path):
    with open(path) as f:      # closed at once: a ResourceWarning would land in a later captured stderr
        return f.read()


def rd_json(path):
    return json.loads(rd_text(path))


def wr_text(path, text):
    with open(path, "w") as f:
        f.write(text)


class Live(base.Env):
    def apply_with(self, value, items, send=None, fetch=None, last_id=1, extra=()):
        env = {} if value is None else {fe.KILL_ENV: value}
        with mock.patch.dict(os.environ, env):
            if value is None:
                os.environ.pop(fe.KILL_ENV, None)
            return self.apply(items, send=send, fetch=fetch, last_id=last_id, extra=extra)
    def live(self, items, **kw):
        return self.apply_with("1", items, **kw)
    def title_send(self, title):
        def send(op, repo, target, *a, **k):
            self.ops.append(op)
            return {"status": "done", "detail": {"_data": {str(target): {"title": title, "number": int(target)}}}}
        return send


class OptIn(Live):
    def test_apply_without_the_switch_is_dry_and_polls_nothing(self):
        rc, out, err = self.apply_with(None, [opened(2, 7)], fetch=self.boom, send=self.boom)
        self.assertEqual((rc, quiet(err)), (0, ""))
        self.assertIn(DRY_LINE, out)
        self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []))
        self.assertNotIn("created KV row", out)
        self.assertNotIn("REFUSED", out)
        self.assertEqual(rd_json(self.state), {"last_id": 1})      # the state is not touched
    def test_dry_switch_reads_nothing_not_even_the_kv(self):
        with mock.patch.object(fe.kv_ledger, "open_live", self.boom):
            rc, out, err = self.apply_with("0", [opened(2, 7)], fetch=self.boom, send=self.boom)
        self.assertEqual((rc, quiet(err)), (0, ""))
        self.assertIn(DRY_LINE, out)
    def test_every_value_but_the_literal_one_is_dry(self):
        for v in ("", " ", "0", "off", "OFF", "FALSE", "true", "True", "yes", "on", "2", "1x", "1 x", "x1", "stop", "no", "01", "1.0", "+1", "-1", "１", "one", "11"):
            self.store.clear()
            del self.ops[:]
            rc, out, err = self.apply_with(v, [opened(2, 7)], fetch=self.boom, send=self.boom)
            self.assertEqual((rc, quiet(err)), (0, ""), repr(v))
            self.assertIn(DRY_LINE, out, repr(v))
            self.assertNotIn("REFUSED", out, repr(v))
            self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []), repr(v))
    def test_the_literal_one_after_strip_is_live(self):
        for v in ("1", " 1", "1 ", "\t1\n"):
            self.store.clear()
            rc, out, err = self.apply_with(v, [opened(2, 7)])
            self.assertEqual((rc, quiet(err)), (0, ""), repr(v))
            self.assertIn("created KV row 7 stage 0", out, repr(v))
            self.assertEqual(self.store["7"]["title"], "Title of 7")
    def test_state_file_check_still_comes_first_and_the_dry_run_has_no_lock(self):
        with mock.patch.dict(os.environ, {fe.KILL_ENV: ""}):
            rc, out, err = self.run_main(["--kv", "--apply"], fetch=self.boom, send=self.boom)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: --apply needs --state-file", out)
        self.apply_with(None, [opened(2, 7)])
        self.assertEqual(os.listdir(self.d.name), ["state.json"])      # dry: no lock file, no .tmp
    def test_docstring_and_help_say_opt_in_and_no_cron_with_apply(self):
        head = "\n".join(fe.__doc__.splitlines()[:12]).lower()
        self.assertIn("BIFROST_FEED_INTAKE_LIVE=1".lower(), head)
        self.assertIn("no cron line with --apply", head)
        self.assertIn("--max-creates", head)
        with mock.patch.object(sys, "argv", ["x"]):
            import argparse
            seen = {}
            real = argparse.ArgumentParser.add_argument
            def spy(self_, *a, **k):
                seen[a[0]] = k.get("help", "")
                return real(self_, *a, **k)
            with mock.patch.object(argparse.ArgumentParser, "add_argument", spy):
                fe.main(["--kv", "--events", self.ev])
        self.assertIn("BIFROST_FEED_INTAKE_LIVE=1", seen["--apply"])
        self.assertIn("no cron line with --apply", seen["--apply"])
        self.assertNotIn("--print-cron", inspect.getsource(fe))      # no --print-cron is added to this tool
        self.assertNotIn("crontab", inspect.getsource(fe).lower())
    def test_the_old_kill_switch_test_is_replaced_by_the_opt_in_pair(self):
        src = rd_text(os.path.join(base.HERE, "test_g11_feed_intake.py"))
        self.assertIn('mock.patch.dict(os.environ, {fe.KILL_ENV: "1"})', src.split("class Dry(")[0])      # the helper sets the switch for every test
        body = src.split("def test_kill_switch_refuses_before_anything_runs")[1].split("    def test_")[0]
        self.assertIn("live switch not set, dry", body)
        self.assertNotIn("REFUSED", body)
        self.assertNotIn("assertEqual(rc, 1", body)


class Audit(Live):
    def test_one_created_line_per_row_and_one_closing_count(self):
        self.store["9"] = {"stage": 1}
        rc, out, err = self.live([opened(2, 7), opened(3, 8), opened(4, 5), opened(5, 9)])
        self.assertEqual(rc, 0, out)
        lines = out.splitlines()
        created = [l for l in lines if l.startswith("created KV row ")]
        self.assertEqual(created, ["created KV row %s stage 0 (rev %d); owner: NOT CHECKED" % (t, r) for t, r in (("7", 1), ("8", 1), ("5", 1))])      # row 2261: the revision is the one read back (the fake get gives 1)
        closing = [l for l in lines if l.startswith("intake: created")]
        self.assertEqual(closing, ["intake: created=3 deferred=0 not_checked=0"])
        self.assertEqual(lines[-1], closing[0])      # the last line, it adds up with the lines above
        self.assertEqual(int(CLOSING.search(out).group(1)), len(created))
    def test_closing_count_adds_up_with_not_checked_lines(self):
        send = lambda op, repo, t, *a, **k: (_ for _ in ()).throw(RuntimeError("x")) if t == "7" else doc_reply(t)
        rc, out, err = self.live([opened(2, 7), opened(3, 8)], send=send)
        self.assertEqual(rc, 2)
        m = CLOSING.search(out)
        self.assertEqual(m.groups(), ("1", "0", "1"))
        self.assertEqual(out.count("NOT CHECKED: ticket"), 1)
    def test_a_dry_run_prints_no_created_line_and_no_closing_line(self):
        self.put([base.tc("7")])
        rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertNotIn("created KV row", out)
        self.assertIsNone(CLOSING.search(out))
        rc, out, err = self.apply_with(None, [opened(2, 7)], fetch=self.boom, send=self.boom)
        self.assertNotIn("created KV row", out)
        self.assertIsNone(CLOSING.search(out))


class Cap(Live):
    def hundred(self):
        return [opened(i + 1, 100 + i) for i in range(1, 101)]      # event ids 2..101, tickets 101..200
    def test_100_new_tickets_create_20_and_defer_80_then_the_next_run_does_20_more(self):
        items = self.hundred()
        rc, out, err = self.live(items)
        self.assertEqual((rc, quiet(err)), (0, ""), out[-300:])
        self.assertEqual(len(self.kvl.guard.calls), 20)
        self.assertEqual(sorted(map(int, self.store)), list(range(101, 121)))      # the oldest events first
        self.assertEqual(self.ops.count("issue.get"), 20)      # no title read for a deferred ticket
        self.assertEqual(CLOSING.search(out).groups(), ("20", "80", "0"))
        self.assertEqual([l for l in out.splitlines() if l.startswith("deferred: ticket ")], ["deferred: ticket %d" % n for n in range(121, 201)])
        self.assertEqual(rd_json(self.state), {"last_id": 1})      # NOT advanced past the deferred tickets
        del self.ops[:]
        rc, out, err = self.apply_with("1", items, last_id=1)
        self.assertEqual((rc, quiet(err)), (0, ""), out[-300:])
        self.assertEqual(sorted(map(int, self.store)), list(range(101, 141)))
        self.assertEqual(len(self.kvl.guard.calls), 40)      # 20 more, the first 20 are not written again
        self.assertEqual(out.count("exists: KV row"), 20)
        self.assertEqual(CLOSING.search(out).groups(), ("20", "60", "0"))
        for _ in range(3):
            self.apply_with("1", items, last_id=1)
        self.assertEqual(sorted(map(int, self.store)), list(range(101, 201)))
        rc, out, err = self.apply_with("1", items, last_id=1)      # all there: deferred 0, the state advances
        self.assertEqual(CLOSING.search(out).groups(), ("0", "0", "0"))
        self.assertEqual(rd_json(self.state)["last_id"], 101)
    def test_cap_below_1_is_refused_and_5_tickets_are_not_deferred(self):
        for v in ("0", "-1", "-100"):
            rc, out, err = self.apply_with("1", [opened(2, 7)], fetch=self.boom, send=self.boom, extra=("--max-creates", v))
            self.assertEqual(rc, 1, v)
            self.assertIn("REFUSED: --max-creates must be 1 or more", out)
            self.assertEqual((self.ops, self.store), ([], {}))
            self.assertEqual(rd_json(self.state), {"last_id": 1})
            self.assertFalse(os.path.exists(self.state + ".lock"))
        rc, out, err = self.live([opened(i, 10 + i) for i in range(2, 7)])
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.store), 5)
        self.assertEqual(CLOSING.search(out).groups(), ("5", "0", "0"))
        self.assertNotIn("deferred: ticket", out)
    def test_cap_values(self):
        rc, out, err = self.live([opened(i, 10 + i) for i in range(2, 6)], extra=("--max-creates", "1"))
        self.assertEqual((len(self.store), CLOSING.search(out).groups()), (1, ("1", "3", "0")))
        self.store.clear()
        rc, out, err = self.live([opened(i, 10 + i) for i in range(2, 6)], extra=("--max-creates", str(10 ** 9)))
        self.assertEqual((len(self.store), CLOSING.search(out).groups()), (4, ("4", "0", "0")))
    def test_cap_that_is_not_a_number_is_a_usage_error_before_anything_runs(self):
        for v in ("x", "nan", "1.5", "", "1e3"):
            with self.assertRaises(SystemExit) as cm:
                self.live([opened(2, 7)], fetch=self.boom, send=self.boom, extra=("--max-creates", v))
            self.assertEqual(cm.exception.code, 2, v)
        self.assertEqual((self.ops, self.store), ([], {}))
    def test_a_failing_ticket_does_not_use_the_cap_and_a_deferred_run_keeps_the_state(self):
        self.kvl.guard.refuse.add("12")
        rc, out, err = self.live([opened(i, 10 + i) for i in range(2, 6)], extra=("--max-creates", "2"))
        self.assertEqual(rc, 2)
        self.assertEqual(sorted(self.store), ["13", "14"])
        self.assertEqual(CLOSING.search(out).groups(), ("2", "1", "1"))
        self.assertEqual(rd_json(self.state), {"last_id": 1})
    def test_a_dry_switch_with_a_bad_cap_is_still_refused(self):
        rc, out, err = self.apply_with(None, [opened(2, 7)], fetch=self.boom, send=self.boom, extra=("--max-creates", "0"))
        self.assertEqual(rc, 1)


class Title(Live):
    def made(self, title, items=None):
        return self.live(items or [opened(2, 7)], send=self.title_send(title))
    def test_control_characters_are_removed_and_length_is_cut_at_256_with_a_note(self):
        rc, out, err = self.made("a\x00b\nc\td\x1be\x7ff\x85g h i‪j‮k⁦l⁩m‎n‏o")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.store["7"]["title"], "a b c d e f g h i j k l m n o")
        self.assertIn("NOT CHECKED: ticket 7: title changed (control characters removed / cut to 256)", out)
        self.assertEqual(rd_json(self.state)["last_id"], 2)      # the row was written: the state advances
        self.assertEqual(CLOSING.search(out).groups(), ("1", "0", "1"))
        self.store.clear()
        rc, out, err = self.made("x" * 300)
        self.assertEqual((rc, self.store["7"]["title"]), (2, "x" * 256))
        self.assertIn("title changed", out)
        self.store.clear()
        rc, out, err = self.made("ok " + "\x00" * 10 + "z" * 400)
        self.assertEqual(self.store["7"]["title"], ("ok " + "z" * 400)[:256])
        self.assertEqual(len(self.store["7"]["title"]), 256)
    def test_a_clean_title_has_no_note_and_exactly_256_is_kept(self):
        rc, out, err = self.made("éé \U0001f600 title")
        self.assertEqual((rc, self.store["7"]["title"]), (0, "éé \U0001f600 title"), out)
        self.assertNotIn("title changed", out)
        self.store.clear()
        rc, out, err = self.made("y" * 256)
        self.assertEqual((rc, self.store["7"]["title"]), (0, "y" * 256))
    def test_empty_after_clean_up_is_not_checked_and_no_row(self):
        for t in ("\x00\x01\x02", "  ‮ \x1b", "\x7f\x85"):
            rc, out, err = self.made(t)
            self.assertEqual((rc, self.store, self.kvl.guard.calls), (2, {}, []), repr(t))
            self.assertIn("NOT CHECKED: ticket 7: issue.get gave no title", out)
            self.assertNotIn("the title is empty", out)
            self.assertEqual(rd_json(self.state)["last_id"], 2)      # non-transient: the state advances, no poison ticket
            self.assertNotIn("Traceback", out + err)
    def test_hostile_titles_never_raise(self):
        for t in ("\ud800", "a\udfffb", "\U0001f600" * 300, "\x1b[31mred\x1b[0m", "‮" * 1000, "z" * 5_000_000, 5, None, ["x"], {"a": 1}, b"x", True, float("nan")):
            self.store.clear()
            rc, out, err = self.made(t)
            self.assertNotIn("Traceback", out + err, repr(t)[:30])
            self.assertIn(rc, (0, 2))
            for row in self.store.values():
                self.assertIsInstance(row["title"], str)
                self.assertLessEqual(len(row["title"]), 256)
                self.assertEqual(row["title"], row["title"].strip())
                row["title"].encode("utf-8")      # storable: no lone surrogate
                self.assertFalse(re.search("[\x00-\x1f\x7f-\x9f  ‪-‮⁦-⁩‎‏]", row["title"]))
    def test_5_mb_and_non_text_titles_create_no_row(self):
        for t in ("z" * 5_000_000, 5, None, ["x"], {"a": 1}, True):
            self.store.clear()
            rc, out, err = self.made(t)
            self.assertEqual((rc, self.store), (2, {}), repr(t)[:30])
    def test_clean_title_function_directly(self):
        f = kv_intake.clean_title
        self.assertEqual(f("a\x00\x00  b"), "a b")
        self.assertEqual(f("  "), "")
        self.assertEqual(f("\ud800x"), "x")
        self.assertEqual(f("é" * 300), "é" * 256)
        self.assertEqual(f("a" * 255 + "\x00" + "b" * 10), "a" * 255)      # cut, then stripped


class Robust(Live):
    def test_kv_close_raising_is_never_a_traceback(self):
        self.kvl.close = mock.Mock(side_effect=RuntimeError("x"))
        rc, out, err = self.live([opened(2, 7)])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Traceback", out + err)
    def test_rows_raising_creates_nothing(self):
        self.kvl.rows = mock.Mock(side_effect=RuntimeError("boom"))
        rc, out, err = self.live([opened(2, 7)])
        self.assertEqual((rc, self.store), (2, {}))
        self.assertNotIn("Traceback", out + err)
    def test_hostile_state_files_with_the_switch_on(self):
        for body in ("[" * 100000, "[1]", "not json", '{"last_id": true}', '{"last_id": "x"}'):
            wr_text(self.state, body)
            with mock.patch.dict(os.environ, {fe.KILL_ENV: "1"}):
                rc, out, err = self.run_main(["--kv", "--apply", "--state-file", self.state], fetch=self.fetch_of([]), send=self.send_ok)
            self.assertEqual(rc, 2, body[:12])
            self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.store, {})
    def test_the_dry_plan_path_is_unchanged_with_and_without_the_switch(self):
        self.put([base.tc("7")])
        outs = []
        for env in ({}, {fe.KILL_ENV: "1"}):
            with mock.patch.dict(os.environ, env):
                outs.append(self.run_main(["--kv", "--events", self.ev]))
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(self.store, {})
        self.assertNotIn(DRY_LINE, outs[0][1])


if __name__ == "__main__":
    unittest.main()
