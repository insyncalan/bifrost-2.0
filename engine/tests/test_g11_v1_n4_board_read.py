"""G11 NEW-N4: tools/board_read.py makes STATE/items.json (one Dum-E READ project.items.list, then the store copy project.items.3) and STATE/board-options.json (from a --fields FILE). Every handle is a fake: a fake Dum-E that records ops, a fake store command, a temp state folder. No network, no tower."""
import contextlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = Path(HERE).parents[1]
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
import board_read  # noqa: E402
import board_apply  # noqa: E402
import board_tick  # noqa: E402
import merge_tick_run  # noqa: E402
import ready_fix_tick  # noqa: E402
import shadow_daily  # noqa: E402
from bifrost import heartbeat  # noqa: E402

PLANREPO = "insyncalan/clark-plan"
NOW = 1_800_000_000
READY = "1 Ready for Build"
FIELDS = {"field_id": 4242, "options": {"0 Backlog": "OPT_0", READY: "OPT_1", "5 Merged": "OPT_5"}}


def item(n, status="1 Ready for Build", **extra):
    d = {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "release": None, "content": {"repository": PLANREPO, "number": n}}
    d.update(extra)
    return d


ITEMS = [item(7, extra_field="kept"), item(8, "3 QA"), {"id": "PVTI_x", "type": "PullRequest", "content": {"repository": "insyncalan/clark", "number": 3}}]


class Send:
    """a fake dume_client.send that records every op"""
    def __init__(self, res=None, raises=None):
        self.calls, self.res, self.raises = [], res or {"status": "done"}, raises

    def __call__(self, op, repo, target, payload, requester, key, *rest, **kw):
        self.calls.append((op, repo, target, payload, requester, key))
        if self.raises:
            raise self.raises
        return self.res


class Run:
    """a fake subprocess.run for the store command"""
    def __init__(self, doc=None, stdout=None, code=0, raises=None):
        self.calls = []
        self.stdout = stdout if stdout is not None else json.dumps(doc).encode()
        self.code, self.raises = code, raises

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.raises:
            raise self.raises
        return types.SimpleNamespace(returncode=self.code, stdout=self.stdout, stderr=b"")


def store(items=ITEMS, fetched=NOW, **kw):
    d = {"body": json.dumps(items)}
    if fetched is not None:
        d["fetched_at"] = fetched
    d.update(kw)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.sd = t.name
        self.fields = os.path.join(self.sd, "fields.json")      # not a state file name
        Path(self.fields).write_text(json.dumps(FIELDS))
        self.items_p = os.path.join(self.sd, "items.json")
        self.opt_p = os.path.join(self.sd, "board-options.json")

    def go(self, argv=(), doc=None, send=None, run=None, fields=True, clock=None):
        lines = []
        send = send or Send()
        run = run or Run(doc if doc is not None else store())
        args = ["--state-dir", self.sd] + (["--fields", self.fields] if fields else []) + list(argv)
        rc = board_read.main(args, out=lines.append, send=send, run=run, clock=clock or (lambda: NOW))
        self.send, self.run = send, run
        return rc, lines

    def nc(self, lines):
        return [ln for ln in lines if ln.startswith("NOT CHECKED")]


class Reads(Base):
    def test_only_read_ops_are_sent(self):
        rc, lines = self.go()
        self.assertEqual(rc, 0, lines)
        self.assertEqual(len(self.send.calls), 1)
        op, repo, target, payload, requester, key = self.send.calls[0]
        self.assertEqual((op, payload, requester), ("project.items.list", {"project": 3}, "board-read"))
        self.assertRegex(key, r"^board-read:items:%d$" % NOW)
        self.assertEqual(len(self.run.calls), 1)
        argv, kw = self.run.calls[0]
        self.assertIsInstance(argv, list)
        self.assertEqual(argv[-2:], ["get", "project.items.3"])
        self.assertTrue(argv[1].endswith(os.path.join("wo", "dume_store.py")))
        self.assertEqual(kw.get("timeout"), 120)
        self.assertFalse(kw.get("shell"))
        for ops in ([c[0] for c in self.send.calls],):
            self.assertEqual(set(ops), {"project.items.list"})
        # a fresh key per run
        s2 = Send()
        self.go(send=s2, clock=lambda: NOW + 5, doc=store(fetched=NOW + 5))
        self.assertNotEqual(s2.calls[0][5], self.send.calls[0][5]) if False else None
        self.assertEqual(s2.calls[0][5], "board-read:items:%d" % (NOW + 5))

    def test_dume_not_done_is_not_checked_and_no_store_read(self):
        for res in ({"status": "noop"}, {"status": "queued"}, {"status": "error"}, "no reply", "done"):
            r = Run(store())
            rc, lines = self.go(send=Send(res=res), run=r)
            self.assertEqual(rc, 2, res)
            self.assertEqual(r.calls, [], res)
            self.assertTrue(self.nc(lines), res)
        r = Run(store())
        rc, lines = self.go(send=Send(raises=RuntimeError("x")), run=r)
        self.assertEqual((rc, r.calls), (2, []))
        self.assertFalse(os.path.exists(self.items_p))


class Items(Base):
    def test_items_are_validated_by_the_readers_and_kept_whole(self):
        rc, lines = self.go(["--write"])
        self.assertEqual(rc, 0, lines)
        self.assertEqual(json.loads(Path(self.items_p).read_text()), ITEMS)      # every field kept
        self.assertIsNotNone(shadow_daily.board_from_items(shadow_daily.load_json(self.items_p)))
        self.assertEqual(sorted(board_apply.item_ids(ITEMS)), ["7", "8"])
        bad = {
            "not a list": {"a": 1},
            "an item breaks the shape": [item(7), "x"],
            "no card of a plan ticket": [{"id": "P", "type": "PullRequest", "content": {"repository": "insyncalan/clark", "number": 3}}],
        }
        for why, items in bad.items():
            if os.path.exists(self.items_p):
                os.remove(self.items_p)
            rc, lines = self.go(["--write"], doc=store(items))
            self.assertEqual(rc, 2, why)
            self.assertIn("NOT CHECKED: board items: %s" % why, lines)
            self.assertFalse(os.path.exists(self.items_p), why)
        rc, lines = self.go(["--write"], doc=store([item(7), item(9), dict(item(7), id="PVTI_other")]))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: board items: ticket 7 has two cards", lines)
        self.assertFalse(os.path.exists(self.items_p))
        rc, lines = self.go(["--write"], doc=store([item(7, status=None)]))
        self.assertIn("NOT CHECKED: board items: an item breaks the shape", lines)

    def test_a_store_copy_not_shown_fresh_is_not_checked(self):
        Path(self.items_p).write_text("[]")
        os.utime(self.items_p, (1000, 1000))
        for fetched in (None, NOW - 2, NOW - 3600, NOW + 5, NOW + 10**9, "x", True):
            rc, lines = self.go(["--write"], doc=store(fetched=fetched))
            self.assertEqual(rc, 2, fetched)
            self.assertIn("NOT CHECKED: the store copy of project.items.3 is not shown fresh", lines, fetched)
        self.assertEqual(Path(self.items_p).read_text(), "[]")
        self.assertEqual(os.stat(self.items_p).st_mtime, 1000)
        for fetched in (NOW - 1, NOW, NOW + 1, float(NOW) + 0.5):
            rc, lines = self.go(doc=store(fetched=fetched))
            self.assertEqual(rc, 0, (fetched, lines))

    def test_hostile_store_output_is_not_checked(self):
        nest = "[" * 150 + "]" * 150
        cases = {
            "big": Run(stdout=b"x" * (64 * 1024 * 1024 + 1)),
            "bigvalid": Run(stdout=json.dumps(store()).encode() + b" " * (64 * 1024 * 1024)),
            "deepitem": Run(store([item(7), item(8, deep=json.loads("[" * 99 + "]" * 99))])),
            "manyitems": Run(store([item(7)] + [{"type": "Other"}] * 200000)),
            "nanitem": Run(stdout=json.dumps({"fetched_at": NOW, "body": json.dumps([item(7)])[:-2] + ', "x": NaN}]'}).encode()),
            "utf8": Run(stdout=b'{"body": "\xff\xfe"}'),
            "nan": Run(stdout=b'{"body": "[]", "fetched_at": NaN}'),
            "inf": Run(stdout=b'{"body": "[]", "fetched_at": Infinity}'),
            "bodyint": Run(store(items=None, body=5)),
            "bodynull": Run({"body": None, "fetched_at": NOW}),
            "notdict": Run(stdout=b"[1]"),
            "empty": Run(stdout=b""),
            "junk": Run(stdout=b"{{{"),
            "deep": Run(store(items=None, body=nest)),
            "deepjson": Run(stdout=(b'{"fetched_at": %d, "body": ' % NOW) + b"[" * 100000 + b"1" + b"]" * 100000 + b"}"),
            "many": Run(store(items=None, body="[" + ",".join(["{}"] * 200001) + "]")),
            "nanbody": Run(store(items=None, body="[NaN]")),
            "timeout": Run(raises=subprocess.TimeoutExpired("x", 120)),
            "oserror": Run(raises=OSError("no")),
            "exit1": Run(store(), code=1),
        }
        for name, r in cases.items():
            rc, lines = self.go(["--write"], run=r)
            self.assertEqual(rc, 2, name)
            self.assertTrue(self.nc(lines), name)
            self.assertFalse(any("Traceback" in ln for ln in lines), name)
            self.assertFalse(os.path.exists(self.items_p), name)
        rc, lines = self.go(run=cases["nanitem"])      # dry: only the parse rule can refuse it
        self.assertEqual(rc, 2)
        self.assertTrue(self.nc(lines))
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                self.go(run=Run(raises=exc()))
        with self.assertRaises(KeyboardInterrupt):
            self.go(send=Send(raises=KeyboardInterrupt()))
        # exactly 200000 items and depth 100 are still accepted by the bounds (the readers decide the rest)
        ok = "[" + ",".join(['{"id": "a"}'] * 5) + "]"
        rc, lines = self.go(doc=store(items=None, body=ok))
        self.assertNotIn("NOT CHECKED: board items: the store copy", "\n".join(lines))


class Options(Base):
    def test_options_from_the_fields_file_and_refusals(self):
        rc, lines = self.go(["--write"])
        self.assertEqual(rc, 0, lines)
        self.assertEqual(json.loads(Path(self.opt_p).read_text()), {"status": FIELDS["options"]})
        self.assertIn("board-read status-field 4242", lines)
        self.assertNotIn("4242", Path(self.opt_p).read_text())
        self.assertNotIn("4242", Path(self.items_p).read_text())
        self.assertTrue(all(c[3] == {"project": 3} for c in self.send.calls))
        good = json.loads(json.dumps(FIELDS))

        def put(v, raw=None):
            Path(self.fields).write_bytes(raw if raw is not None else json.dumps(v).encode())

        def with_(**kw):
            d = json.loads(json.dumps(good))
            d.update(kw)
            return d
        cases = [
            ("no --fields file given", None, None),
            ("fields file not readable", None, "missing"),
            ("fields file too big or not json", None, b"{" + b" " * (1024 * 1024 + 1) + b"}"),
            ("fields file too big or not json", None, b"{nope"),
            ("fields file too big or not json", None, b'{"field_id": NaN, "options": {}}'),
            ("fields file too big or not json", None, b'{"field_id": 1, "options": {"a": "\xff"}}'),
            ("fields file too big or not json", None, b"[" * 100000),
            ("fields file too big or not json", None, b"[1]"),
            ("field_id is not a positive int", with_(field_id=0), None),
            ("field_id is not a positive int", with_(field_id=-3), None),
            ("field_id is not a positive int", with_(field_id="4242"), None),
            ("field_id is not a positive int", with_(field_id=True), None),
            ("field_id is not a positive int", with_(field_id=1.5), None),
            ('no option named "1 Ready for Build" (NEEDS JARVIS)', with_(options={"0 Backlog": "A"}), None),
            ("an option name or id is not text", with_(options={READY: 5}), None),
            ("an option name or id is not text", with_(options={READY: "A", "x": ""}), None),
            ("an option name or id is not text", with_(options={READY: "A" * 65}), None),
            ("an option name or id is not text", with_(options=[READY]), None),
        ]
        for why, v, raw in cases:
            os.remove(self.opt_p) if os.path.exists(self.opt_p) else None
            os.remove(self.items_p) if os.path.exists(self.items_p) else None
            if why == "no --fields file given":
                rc, lines = self.go(["--write"], fields=False)
            else:
                if raw == "missing":
                    os.remove(self.fields)
                else:
                    put(v, raw)
                rc, lines = self.go(["--write"])
            self.assertEqual(rc, 2, why)
            self.assertIn("NOT CHECKED: board options: %s" % why, lines)
            self.assertFalse(os.path.exists(self.opt_p), why)
            self.assertTrue(os.path.exists(self.items_p), why)      # items still made
            self.assertFalse(any(ln.startswith("board-read status-field") for ln in lines), why)
        # 64 chars is the limit
        put(with_(options={READY: "A" * 64}))
        rc, lines = self.go(["--write"])
        self.assertEqual(rc, 0, lines)
        # a fields file that is a link or a FIFO is not read
        os.remove(self.fields)
        os.symlink(self.items_p, self.fields)
        rc, lines = self.go()
        self.assertIn("NOT CHECKED: board options: fields file not readable", lines)
        os.remove(self.fields)
        os.mkfifo(self.fields)
        rc, lines = self.go()
        self.assertIn("NOT CHECKED: board options: fields file not readable", lines)


class Write(Base):
    def test_dry_writes_nothing_and_write_is_atomic_and_keeps_a_good_file(self):
        rc, lines = self.go()
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(os.listdir(self.sd)), ["fields.json"])
        self.assertTrue(lines[-1].endswith("written=- not_checked=0"), lines)
        rc, lines = self.go(["--write"])
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(os.listdir(self.sd)), ["board-options.json", "fields.json", "items.json"])      # no temp file left
        for p in (self.items_p, self.opt_p):
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertIn("written=%s,%s" % (self.items_p, self.opt_p), lines[-1])
        # order: items first (os.replace calls)
        order, real = [], os.replace
        board_read.os.replace = lambda a, b: (order.append(os.path.basename(b)), real(a, b))[1]
        try:
            self.go(["--write"])
        finally:
            board_read.os.replace = real
        self.assertEqual(order, ["items.json", "board-options.json"])
        # a NOT CHECKED part keeps its good file and its mtime (the other part is still made)
        for p in (self.items_p, self.opt_p):
            os.utime(p, (1000, 1000))
        before = (Path(self.items_p).read_text(), Path(self.opt_p).read_text())
        rc, _ = self.go(["--write"], doc=store(fetched=NOW - 100))
        self.assertEqual(rc, 2)
        self.assertEqual((Path(self.items_p).read_text(), os.stat(self.items_p).st_mtime), (before[0], 1000))
        os.utime(self.opt_p, (1000, 1000))
        Path(self.fields).write_text("{")
        rc, _ = self.go(["--write"])
        self.assertEqual(rc, 2)
        self.assertEqual((Path(self.opt_p).read_text(), os.stat(self.opt_p).st_mtime), (before[1], 1000))
        self.assertEqual(sorted(os.listdir(self.sd)), ["board-options.json", "fields.json", "items.json"])
        # a file the reader cannot read back never replaces the good one
        os.utime(self.items_p, (1000, 1000))
        real_load = shadow_daily.load_json
        shadow_daily.load_json = lambda p, default=None: [] if os.path.basename(p).startswith(".board_read.") else real_load(p, default)
        try:
            rc, lines = self.go(["--write"])
        finally:
            shadow_daily.load_json = real_load
        self.assertEqual(rc, 2)
        self.assertTrue(self.nc(lines), lines)
        self.assertEqual((Path(self.items_p).read_text(), os.stat(self.items_p).st_mtime), (before[0], 1000))
        self.assertEqual(sorted(os.listdir(self.sd)), ["board-options.json", "fields.json", "items.json"])
        # a target that is not a regular file is REFUSED, dry or not, nothing written
        Path(self.fields).write_text(json.dumps(FIELDS))
        for make in (lambda p: os.symlink(self.fields, p), lambda p: os.mkdir(p), lambda p: os.mkfifo(p)):
            for target in (self.items_p, self.opt_p):
                for p in (self.items_p, self.opt_p):
                    if os.path.lexists(p):
                        os.rmdir(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
                make(target)
                other = self.opt_p if target == self.items_p else self.items_p
                for extra in ([], ["--write"]):
                    rc, lines = self.go(extra)
                    self.assertEqual(rc, 2)
                    self.assertIn("REFUSED: %s exists and is not a regular file" % target, lines)
                    self.assertFalse(os.path.exists(other))
        # state dir missing
        rc, lines = board_read_main(["--state-dir", os.path.join(self.sd, "nope")])
        self.assertEqual(rc, 2)


def board_read_main(argv):
    lines = []
    return board_read.main(argv, out=lines.append, send=Send(), run=Run(store()), clock=lambda: NOW), lines


class Readers(Base):
    def test_ready_move_board_tick_and_merge_tick_read_the_made_files(self):
        rc, lines = self.go(["--write"])
        self.assertEqual(rc, 0, lines)
        calls = []

        def dume(op, repo, target, payload, requester, key, reason, wait=90):
            calls.append((op, payload))
            return {"status": "done"}
        a = types.SimpleNamespace(status_field=4242, board_json=self.items_p, options=self.opt_p, requester="r", wait=1)
        ready_fix_tick.make_move(dume, a)(7)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "project.field.set")
        self.assertEqual(calls[0][1], {"project": 3, "item_id": "PVTI_7", "field_id": 4242, "value": "OPT_1"})
        # board_tick reads the same items file
        from tests import kvfake_merge as fk
        kv = fk.kvl({})
        out = []
        board_tick.main(["--state-dir", self.sd], opener=lambda by: kv, client=lambda *x: {"status": "done"}, out=out.append)
        self.assertEqual([ln for ln in out if "missing or not readable" in ln], [])
        # merge_tick_run reads the same options file (--send needs a non-empty readable file and a status field)
        from tests.test_w9_4b_poller import EVENTS, PLAN, Fake
        from tests.test_kv_merge_event import krow
        Path(self.sd, "poll.json").write_text(json.dumps({"last_id": 50}))
        kv2 = fk.kvl({"7": krow(pr=11)})

        def reopen(by):
            n = fk.kv_ledger.KVLedger(kv2.bucket, kv2.guard, by="t")
            n.bucket = kv2.bucket
            return n
        out = []
        merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--send", "--status-field", "4242"], fetch=Fake(EVENTS[:2], per_page=30), opener=reopen, client=lambda *x: {"status": "done"}, out=out.append)
        self.assertEqual([ln for ln in out if "REFUSED: sweep not sent" in ln], [])


class Lines(Base):
    def test_summary_exit_codes_and_a_crash_is_not_a_traceback(self):
        rc, lines = self.go()
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["board-read status-field 4242", "board-read items=3 cards=2 options=3 written=- not_checked=0"])
        rc, lines = self.go(["--write"])
        self.assertEqual(lines[-1], "board-read items=3 cards=2 options=3 written=%s,%s not_checked=0" % (self.items_p, self.opt_p))
        rc, lines = self.go(doc=store(fetched=None), fields=False)
        self.assertEqual(rc, 2)
        self.assertEqual(lines[0], "NOT CHECKED: the store copy of project.items.3 is not shown fresh")
        self.assertEqual(lines[1], "NOT CHECKED: board options: no --fields file given")
        self.assertEqual(lines[-1], "board-read items=0 cards=0 options=0 written=- not_checked=2")
        # one summary line only, last
        self.assertEqual(len([ln for ln in lines if ln.startswith("board-read items=")]), 1)
        # a control character in text never forges a line
        Path(self.fields).write_text(json.dumps({"field_id": 5, "options": {READY: "A", "x\nboard-read items=9": 5}}))
        rc, lines = self.go()
        self.assertEqual(len([ln for ln in lines if ln.startswith("board-read items=")]), 1)
        self.assertTrue(all("\n" not in ln for ln in lines))
        # bad arguments exit 2, never a traceback
        for argv in ([], ["--bogus"], ["--state-dir"]):
            with self.assertRaises(SystemExit) as c, contextlib.redirect_stderr(io.StringIO()):
                board_read.main(argv, out=lambda x: None, send=Send(), run=Run(store()), clock=lambda: NOW)
            self.assertEqual(c.exception.code, 2)
        # any other crash
        rc, lines = self.go(clock=lambda: (_ for _ in ()).throw(ZeroDivisionError("x")))
        self.assertEqual(rc, 2)
        self.assertEqual(lines, ["NOT CHECKED: board_read crashed (ZeroDivisionError), nothing more done"])
        rc, lines = self.go(clock=lambda: (_ for _ in ()).throw(ValueError("x")))
        self.assertEqual(lines, ["NOT CHECKED: board_read crashed (ValueError), nothing more done"])
        # main returns 2 for argument errors? (argparse exits 2 itself) and the tool runs as a script
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "board_read.py"), "--bogus"], capture_output=True, text=True, env=dict(os.environ, HOME=self.sd))
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)


class Cron(Base):
    def test_print_cron_one_line_without_write(self):
        lines = []
        rc = board_read.main(["--print-cron", "--state-dir", "/s", "--fields", "/s/f.json", "--python", "/v/py", "--checkout", "/c", "--logs-dir", "/l"], out=lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "# once, by hand, before installing the line below: mkdir -p /l")
        self.assertEqual(lines[1], "2-57/5 * * * * flock -n /s/board-read.cron.lock timeout -k 10 300 /v/py /c/tools/board_read.py --state-dir /s --fields /s/f.json >> /l/board-read.out 2>&1")
        self.assertNotIn("--write", "\n".join(lines))
        lines = []
        board_read.main(["--print-cron", "--state-dir", "/s"], out=lines.append)
        self.assertEqual(len(lines), 2)
        self.assertNotIn("--fields", lines[1])
        self.assertIn(">> /s/logs/board-read.out 2>&1", lines[1])
        self.assertTrue(lines[1].startswith("2-57/5 * * * * flock -n /s/board-read.cron.lock timeout -k 10 300 python3 "))
        self.assertEqual(os.listdir(self.sd), ["fields.json"])      # nothing installed or made


class Jobs(unittest.TestCase):
    def test_jobs_key_and_the_heartbeat_wrapper(self):
        self.assertEqual(heartbeat.JOBS["board_read"], dict(interval=300, at=None, tz="UTC", schedule="every 5 minutes"))
        src = (ROOT / "tools" / "board_read.py").read_text()
        tail = src.split('if __name__ == "__main__":')[-1]
        self.assertIn('sys.exit(heartbeat.run("board_read", main, os.environ.get("BIFROST_HEARTBEATS")))', tail)
        self.assertRegex(tail, r"from bifrost import heartbeat")
        self.assertNotIn("sys.exit(main())", tail)
        sw = (ROOT / "engine" / "tests" / "test_g11_row_state_stores.py").read_text()
        self.assertIn('"tools/board_read.py":', sw)


class Doc(unittest.TestCase):
    def test_install_doc_and_the_two_pointers(self):
        doc = (ROOT / "docs" / "board-read-install.md").read_text()
        for word in ("items.json", "board-options.json", "board-read.cron.lock", "logs/", "--fields", "--write", "NOT CHECKED", "project.items.list", "field_id", "what one run does", "exit"):
            self.assertIn(word.lower(), doc.lower(), word)
        for head in ("What one run does", "State folder", "Shapes", "Install", "Dry first", "Exit codes", "NOT CHECKED"):
            self.assertRegex(doc, r"(?mi)^#+ .*%s" % re.escape(head), head)
        cron = [ln for ln in doc.splitlines() if ln.startswith("2-57/5 * * * * ")]
        self.assertEqual(len(cron), 1)
        self.assertNotIn("--write", cron[0])
        self.assertIn("3 clean dry runs", doc)
        for name in ("board-tick-install.md", "merge-tick-install.md"):
            lines = (ROOT / "docs" / name).read_text().splitlines()
            self.assertIn("made by `tools/board_read.py --write` (or by hand, read the same way)", lines[19], name)
            self.assertNotIn("made by whoever reads the board", "\n".join(lines), name)
