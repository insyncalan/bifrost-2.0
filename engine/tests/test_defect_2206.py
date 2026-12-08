"""Row 2206: tools/v3_acceptance_run.py reads ONE ticket's stage events (the ENGINE_EVENTS stream through stage_events.read_events), its KV row and the stored board files, and feeds v3_acceptance.check. READ ONLY.
Everything is injected: a stub KV opener that raises on any write, a stub event reader, temp files. No live KV, no stream, no Dum-E, no tick. No test is skipped."""
import ast
import importlib
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import board_queue  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "v3_acceptance_run.py")
T = "2027"
PLAN = "insyncalan/clark-plan"


def tool():
    return importlib.import_module("v3_acceptance_run")


class KV:
    """A stand-in for the opened KVLedger: reads work, every write path raises."""
    def __init__(self, rows, boom=None):
        self.r, self.boom, self.closed = rows, boom, 0

    def rows(self):
        if self.boom is not None:
            raise self.boom
        return self.r

    def failed_lines(self):
        return []

    def close(self):
        self.closed += 1

    def _no(self, *a, **k):
        raise AssertionError("the KV was written to")
    move = back_move = set_p_rank = set = put = write = delete = _no


class Stream:
    """A stand-in for the stream reader: read_all() -> [(subject, bytes)]."""
    def __init__(self, lines=None, boom=None):
        self.lines, self.boom = lines or [], boom

    def read_all(self):
        if self.boom is not None:
            raise self.boom
        return self.lines


def line(ticket, frm, to, rev, actor="pickup", role=None, ts=None, drop=None, result=None):
    ev = {"ticket": ticket, "from": frm, "to": to, "ts": ts if ts is not None else 1700000000 + rev, "actor": actor, "role": role, "basis": "ledger write rev %d" % rev, "pr": None, "source_rev": rev}
    if result is not None:
        ev["result"] = result
    if drop:
        del ev[drop]
    return ("ENGINE_EVENTS.stage.%s" % ticket, json.dumps(ev).encode())


def trail(stages=(0, 1, 2, 3, 4, 5, 6), result="pass", **kw):
    """one event per stage, revision = position + 1; each carries the result "pass" (None = none recorded)"""
    return [line(T, None if i == 0 else stages[i - 1], s, i + 1, result=result, **kw) for i, s in enumerate(stages)]


def orders(stages=(0, 1, 2, 3, 4, 5, 6)):
    return [{"ticket": T, "kind": "BOARD_SET", "payload": {"field": "status", "value": board_queue.status_text(s, None)}, "idem_key": "BOARD_SET:%s:status:seq%d" % (T, i + 1)} for i, s in enumerate(stages) if i]


def item(number=2027, status=None, release="v1.2.3"):
    return {"type": "Issue", "id": "i%d" % number, "status": status or board_queue.status_text(6, None), "release": release, "content": {"repository": PLAN, "number": number}}


def store_doc(items, fetched=None):
    """the Dum-E store doc `dume_store.py get project.items.3` prints: {fetched_at, body = the items as json text}; fetched = seconds before now (default one minute)"""
    import time
    return {"fetched_at": time.time() - (60 if fetched is None else fetched), "body": json.dumps(items)}


class Run2206(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = {}

    def put(self, name, data, raw=False):
        p = os.path.join(self.tmp.name, name + ".json")
        with open(p, "w") as f:
            f.write(data if raw else json.dumps(data))
        self.paths[name] = p
        return p

    def run_it(self, ticket=T, lines=None, rows=None, items=None, board=None, notifier=None, messages=None, kv_boom=None, stream_boom=None, opener=True, files=None):
        """-> (rc, output lines). A file given as None is not passed; otherwise its default is the good one."""
        good = {"items": store_doc([item()]), "board": orders(), "notifier": [], "messages": []}
        for k, v in (("items", items), ("board", board), ("notifier", notifier), ("messages", messages)):
            if v is not None:
                good[k] = store_doc(v) if k == "items" and isinstance(v, list) else v
        for k in ("board", "notifier", "messages"):      # row 2232: the three exports are {written_at, rows}
            if isinstance(good[k], list):
                good[k] = {"written_at": int(time.time()) - 600, "rows": good[k]}
        args = [ticket]
        for k, flag in (("items", "--items"), ("board", "--board-orders"), ("notifier", "--notifier"), ("messages", "--messages")):
            p = (files or {}).get(k) or self.put(k, good[k])
            args += [flag, p]
        out = []
        rows = {T: {"stage": 6, "stage_numbering": 2, "sub_state": None}} if rows is None else rows
        opn = (lambda by: KV(rows, kv_boom)) if opener else (lambda by: None)
        rc = tool().main(args, out=out.append, opener=opn, reader=lambda: Stream(trail() if lines is None else lines, stream_boom))
        return rc, out

    def test_the_script_reads_events_and_calls_check(self):
        calls = []
        m = tool()
        real = m.v3_acceptance.check
        m.v3_acceptance.check = lambda *a, **k: calls.append(a) or real(*a, **k)
        try:
            rc, out = self.run_it()
        finally:
            m.v3_acceptance.check = real
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], T)
        self.assertEqual([e["stage"] for e in calls[0][1]], [0, 1, 2, 3, 4, 5, 6])
        text = "\n".join(out)
        self.assertIn(T, out[0])
        for ap in ("AP1", "AP2", "AP3"):
            self.assertEqual(len([x for x in out if x.startswith(ap + " ")]), 1, text)
        self.assertTrue(all(x.split()[1] == "PASS:" for x in out if x.startswith("AP")), text)

    def test_the_script_imports_no_move_and_writes_nothing(self):
        src = open(TOOL).read()
        tree = ast.parse(src)
        bad = []
        for n in ast.walk(tree):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in n.names] + ([n.module] if isinstance(n, ast.ImportFrom) and n.module else [])
                bad += [x for x in names if "tick" in x or "back_move" in x or x.split(".")[-1] == "move"]
            if isinstance(n, ast.Attribute) and n.attr in ("move", "back_move", "set_p_rank", "write", "put"):
                bad.append("." + n.attr)
        self.assertEqual(bad, [])
        # a KV whose every write raises is opened, read and closed; the run still passes
        made = []
        self.run_it()      # makes the input files
        kv = KV({T: {"stage": 6, "stage_numbering": 2}})
        out = []
        rc = tool().main([T, "--items", self.paths["items"], "--board-orders", self.paths["board"], "--notifier", self.paths["notifier"], "--messages", self.paths["messages"]], out=out.append, opener=lambda by: made.append(by) or kv, reader=lambda: Stream(trail()))
        self.assertEqual((rc, kv.closed), (0, 1), out)
        self.assertEqual(len(made), 1)

    def test_an_unreadable_input_is_not_checked_rc_2(self):
        cases = {
            "kv does not open": dict(opener=False),
            "kv rows raise": dict(kv_boom=OSError("down")),
            "no row for the ticket": dict(rows={"9": {"stage": 1, "stage_numbering": 2}}),
            "events are not a list": dict(files={"board": None}, board={"a": 1}),
            "board items missing": dict(files={"items": os.path.join(self.tmp.name, "nope.json")}),
            "stream raises": dict(stream_boom=OSError("down")),
        }
        for name, kw in cases.items():
            if kw.get("files", {}).get("board", 1) is None:
                kw = dict(board={"a": 1})      # the board orders file holds an object, not a list
            rc, out = self.run_it(**kw)
            self.assertEqual(rc, 2, (name, out))
            self.assertTrue(any("NOT CHECKED" in x for x in out), (name, out))
            self.assertFalse(any(x.startswith("AP") and " PASS:" in x and x.split()[0] == "AP1" for x in out), (name, out))

    def test_six_moves_pass_and_a_bad_trail_fails_naming_the_move(self):
        rc, out = self.run_it()
        self.assertEqual(rc, 0, out)
        for name, stages, named in (
                ("missing 3 -> 4", (0, 1, 2, 3, 5, 6), "3 -> 4"),
                ("out of order", (0, 1, 3, 2, 4, 5, 6), "1 -> 3"),
                ("repeated", (0, 1, 2, 3, 2, 3, 4, 5, 6), "3 -> 2")):
            rc, out = self.run_it(lines=trail(stages), board=orders(stages))
            self.assertEqual(rc, 1, (name, out))
            ap1 = [x for x in out if x.startswith("AP1 ")][0]
            self.assertIn("FAIL", ap1)
            self.assertIn(named, ap1, name)

    def test_hostile_events_are_never_a_pass_or_a_crash(self):
        deep = "[" * 100000 + "]" * 100000
        fifo = os.path.join(self.tmp.name, "fifo.json")
        os.mkfifo(fifo)
        cases = {
            "non-int stage": dict(lines=trail()[:3] + [line(T, 2, "x", 4)]),
            "bool stage": dict(lines=trail()[:3] + [line(T, 2, True, 4)]),
            "huge stage": dict(lines=trail()[:3] + [line(T, 2, 10 ** 40, 4)]),
            "nan stage": dict(lines=trail()[:3] + [("ENGINE_EVENTS.stage.%s" % T, b'{"ticket": "2027", "from": 2, "to": NaN, "ts": 1, "actor": "a", "role": null, "basis": "b", "pr": null, "source_rev": 4}')]),
            "missing ts": dict(lines=trail()[:3] + [line(T, 2, 3, 4, drop="ts")]),
            "person is the cause": dict(messages=[{"ticket": T, "text": "move it"}]),
            "person role on a move": dict(lines=trail(role="Alan")),
            "release unset": dict(items=[item(release=None)]),
            "release blank": dict(items=[item(release="")]),
            "deep json": dict(files={"messages": self.put("deep", deep, raw=True)}),
            "fifo": dict(files={"notifier": fifo}),
            "not json": dict(files={"items": self.put("junk", "{not json", raw=True)}),
        }
        for name, kw in cases.items():
            try:
                rc, out = self.run_it(**kw)
            except Exception as e:      # noqa: BLE001  a traceback is the failure this test is for
                self.fail("%s: raised %r" % (name, e))
            self.assertIn(rc, (1, 2), (name, out))
            self.assertFalse(any(x.startswith("AP") and " PASS" in x for x in out) and rc == 0, (name, out))

    def test_a_duplicate_event_is_read_once_and_the_trail_stays_good(self):
        rc, out = self.run_it(lines=trail() + [line(T, 5, 6, 7), line(T, 0, 6, 7)])
        self.assertEqual(rc, 0, out)      # exactly PASS: the stream keeps one event per key, the second copy is read once
        self.assertEqual([x.split(":")[0] for x in out if x.startswith(("AP", "NOTIFY"))], ["AP1 PASS", "AP2 PASS", "NOTIFY PASS", "AP3 PASS"], out)

    def test_two_cards_for_one_ticket_are_not_checked(self):
        # board_from_items keeps the LAST card, so the order of the two must never decide: every order is NOT CHECKED rc 2, never PASS or FAIL
        back = board_queue.status_text(1, None)
        for name, items in (("backlog then released", [item(status=back, release=None), item()]), ("released twice", [item(), item()]), ("released then backlog", [item(), item(status=back, release=None)])):
            rc, out = self.run_it(items=items)
            self.assertEqual(rc, 2, (name, out))
            self.assertFalse(any(" PASS" in x and x.startswith("AP3") for x in out), (name, out))
            self.assertTrue(any("two cards" in x for x in out), (name, out))
        rc, out = self.run_it(items=[item(), item(number=9999)])      # a card of another ticket is not a second card
        self.assertEqual(rc, 0, out)

    def test_a_fail_result_on_an_event_reaches_the_judge(self):
        # the real result field of the stream event is carried: fail with no notifier row is rc 1; fail with a sent NOTIFY to a lead is not a fail
        bad = trail()
        ev = json.loads(bad[3][1])
        ev["result"] = "fail"
        bad[3] = (bad[3][0], json.dumps(ev).encode())
        rc, out = self.run_it(lines=bad)
        self.assertEqual(rc, 1, out)
        self.assertTrue(any(x.startswith("NOTIFY FAIL") for x in out), out)
        calls = []
        m = tool()
        real = m.v3_acceptance.check
        m.v3_acceptance.check = lambda *a, **k: calls.append(a) or real(*a, **k)
        try:
            self.run_it(lines=bad)
        finally:
            m.v3_acceptance.check = real
        self.assertEqual([e["result"] for e in calls[0][1]], ["pass", "pass", "pass", "fail", "pass", "pass", "pass"])

    def test_an_unknown_result_is_not_checked_never_a_pass(self):
        for val in ("FAIL", "weird", 5, ["fail"], True, "not checked"):
            bad = trail()
            ev = json.loads(bad[2][1])
            ev["result"] = val
            bad[2] = (bad[2][0], json.dumps(ev).encode())
            rc, out = self.run_it(lines=bad)
            self.assertEqual(rc, 2, (val, out))
            self.assertTrue(any("NOT CHECKED" in x for x in out), (val, out))

    def test_the_items_age_is_the_fetched_at_in_the_store_doc_never_the_file_mtime(self):
        import time
        now = time.time()
        for name, f in (("7 hours old", now - 7 * 3600), ("a day old", now - 86400), ("future", now + 3600), ("a string", "x"), ("a bool", True), ("none", None), ("huge", 1e300)):
            doc = {"fetched_at": f, "body": json.dumps([item()])}
            rc, out = self.run_it(files={"items": self.put("it_" + name.replace(" ", "_"), doc)})
            self.assertEqual(rc, 2, (name, out))
            self.assertTrue(any("NOT CHECKED" in x and "items" in x and "fetched_at" in x for x in out), (name, out))
        rc, out = self.run_it(files={"items": self.put("it_nofield", {"body": json.dumps([item()])})})
        self.assertEqual(rc, 2, out)
        p = self.put("it_stale_fresh_mtime", {"fetched_at": now - 9 * 3600, "body": json.dumps([item()])})
        os.utime(p, (now - 3600, now - 3600))      # stale content with a fresh file time: must not pass
        rc, out = self.run_it(files={"items": p})
        self.assertEqual(rc, 2, out)
        p = self.put("it_fresh_old_mtime", {"fetched_at": now - 5 * 3600, "body": json.dumps([item()])})
        os.utime(p, (now - 30 * 3600, now - 30 * 3600))      # fresh content in an old file: the mtime is never read
        rc, out = self.run_it(files={"items": p})
        self.assertEqual(rc, 0, out)
        rc, out = self.run_it(files={"items": self.put("it_bare_list", [item()])})      # the old bare list has no time: NOT CHECKED
        self.assertEqual(rc, 2, out)

    def test_no_result_recorded_is_notify_not_checked_never_pass(self):
        rc, out = self.run_it(lines=trail(result=None))
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOTIFY NOT CHECKED") for x in out), out)
        self.assertFalse(any(x.startswith("NOTIFY PASS") for x in out), out)
        self.assertFalse(any("no failure" in x for x in out), out)

    def test_the_messages_file_age_is_not_read_and_the_tool_declares_the_limit(self):
        import time
        self.run_it()
        p = self.paths["messages"]
        now = time.time()
        for age in (7 * 3600, -3600, 40 * 3600):
            os.utime(p, (now - age, now - age))
            rc, out = self.run_it(files={"messages": p})
            self.assertEqual(rc, 0, (age, out))      # no mtime check: a file time says nothing about the content
        doc = open(TOOL).read().split('"""')[1]
        self.assertTrue(any(x.startswith("LIMIT") and "messages" in x and "current" in x for x in doc.splitlines()), "the messages age limit is not declared")

    def test_no_event_of_the_ticket_is_not_checked_rc_2_not_a_fail(self):
        other = [line("9999", None, 0, 1, result="pass")]
        for name, lines in (("empty", []), ("another ticket", other)):
            rc, out = self.run_it(lines=lines)
            self.assertEqual(rc, 2, (name, out))
            self.assertTrue(any("NOT CHECKED" in x for x in out), (name, out))
            self.assertFalse(any("FAIL" in x for x in out), (name, out))

    def test_the_change_touches_only_the_new_tool_and_its_tests(self):
        # AP6 is a static check (no git state, which would go red on later PRs): the tool imports only read-side modules, opens no file for writing, and never names the judge's rules or the guard file for editing.
        src = open(TOOL).read()
        tree = ast.parse(src)
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods |= {(n.module or "") + "." + a.name for a in n.names}
        allowed = {"argparse", "json", "os", "re", "stat", "sys", "time", "shadow_daily", "bifrost.board_queue", "bifrost.kv_ledger", "bifrost.stage_events", "bifrost.stage_events_store", "bifrost.v3_acceptance"}
        self.assertEqual(mods - allowed, set())
        for bad in ("O_WRONLY", "O_RDWR", "O_CREAT", "os.replace", "os.rename", "os.remove", "os.unlink", "mkstemp", "'w'", '"w"', "'a'", '"a"'):
            self.assertNotIn(bad, src)
        self.assertTrue(os.path.isfile(TOOL) and os.path.isfile(os.path.join(HERE, "test_defect_2206.py")))


if __name__ == "__main__":
    unittest.main()
