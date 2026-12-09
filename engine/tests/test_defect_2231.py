"""Row 2231: tools/acceptance_evidence.py prints the evidence list (nine fields of plan 2.6) of ONE ticket, each with its source and read time, NOT CHECKED where a source cannot be read. READ ONLY.
Everything is injected: a stub KV whose every write raises, a stub event reader, temp files. No live KV, stream, log or GitHub. It needs rows 2206 (tools/v3_acceptance_run.py) and 2211 (v3_acceptance.norm_ticket) merged: they are imported, never copied. No test is skipped."""
import ast
import importlib
import json
import os
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import board_queue  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "acceptance_evidence.py")
T = "2231"
PLAN = "insyncalan/clark-plan"
SHA = "a" * 40
SHA2 = "b" * 40
def NOW():
    return int(time.time()) + 5      # the reader of row 2206 compares the file time of --items with it: never earlier than the file
FIELDS = ("kv_row", "fix_log", "job_logs", "gh_pr_facts", "controls", "notifier_outbox", "headless_watch_log", "wall_time", "six_move_check")
TAB = "\t"


def tool():
    return importlib.import_module("acceptance_evidence")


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
    move = back_move = set_p_rank = set = put = write = delete = create = update = _no


class Stream:
    def __init__(self, lines=None, boom=None):
        self.lines, self.boom = lines or [], boom

    def read_all(self):
        if self.boom is not None:
            raise self.boom
        return self.lines


def line(ticket, frm, to, rev, actor="pickup", role=None, ts=None):
    ev = {"ticket": ticket, "from": frm, "to": to, "ts": ts if ts is not None else 1700000000 + rev * 3600, "actor": actor, "role": role, "basis": "ledger write rev %d" % rev, "pr": None, "source_rev": rev, "result": "pass"}
    return ("ENGINE_EVENTS.stage.%s" % ticket, json.dumps(ev).encode())


def trail(stages=(0, 1, 2, 3, 4, 5, 6), **kw):
    return [line(T, None if i == 0 else stages[i - 1], s, i + 1, **kw) for i, s in enumerate(stages)]


def orders(stages=(0, 1, 2, 3, 4, 5, 6)):
    return [{"ticket": T, "kind": "BOARD_SET", "payload": {"field": "status", "value": board_queue.status_text(s, None)}, "idem_key": "BOARD_SET:%s:status:seq%d" % (T, i + 1)} for i, s in enumerate(stages) if i]


def item(number=2231, status=None, release="v1.2.3"):
    return {"type": "Issue", "id": "i%d" % number, "status": status or board_queue.status_text(6, None), "release": release, "content": {"repository": PLAN, "number": number}}


def store_doc(items):
    """The Dum-E store doc {fetched_at, body} that tools/v3_acceptance_run.py reads for --items."""
    return {"fetched_at": int(time.time()) - 10, "body": json.dumps(items)}


EXPORT_FLAGS = ("--board-orders", "--notifier", "--messages")


def good_row():
    return {"stage": 6, "stage_numbering": 2, "sub_state": None, "pr": 77, "release": "v1.2.3", "gate0": {"by": "intake", "ts": 1}, "gate7": {"merge_sha": SHA, "pr": 77, "by": "merge_tick_run", "ts": 2}}


def fix_line(by, row=T, cmd="move"):
    return TAB.join(("07-12-2026 08:00:00 Dubai", cmd, "row " + row, "by " + by, "stage 5 -> 6", "reason: x", "APPLIED", "rev 9"))


GOOD_FIX = "\n".join([fix_line("merge-tick-run"), fix_line("drift-daily"), fix_line("release_tick"), fix_line("person-a", row="9")]) + "\n"


class Run2231(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.paths = {}

    def put(self, name, data, raw=False):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(data if raw or isinstance(data, str) else json.dumps(data))
        self.paths[name] = p
        return p

    def files(self, **over):
        """-> argv tail with the good files; over[name] = None leaves the flag out, a str is a path, anything else is the content."""
        good = {
            "--items": ("items.json", store_doc([item()])), "--board-orders": ("board.json", orders()), "--notifier": ("notifier.json", []), "--messages": ("messages.json", []),
            "--fix-log": ("ledger-fixes.log", GOOD_FIX), "--job-log": ("job.log", "pickup 2231 ok\nmerge 2231 ok\nother 99\n"),
            "--gh-facts": ("gh.json", {"ticket": T, "pr": 77, "pr_state": "merged", "head_sha": SHA2, "merge_sha": SHA, "merged_at": "2026-12-07T01:00:00Z"}),
            "--watch-log": ("watch.log", "headless_watch 2231 fine\n"),
        }
        args = []
        for flag, (name, content) in good.items():
            key = flag[2:]
            if key in over:
                v = over[key]
                if v is None:
                    continue
                if isinstance(v, os.PathLike) or (isinstance(v, str) and v.startswith("/")):
                    args += [flag, str(v)]
                    continue
                content = v
            if flag in EXPORT_FLAGS and isinstance(content, list):      # row 2232: an export is {"written_at": int, "rows": [...]}, the exporter's own clock inside the json
                content = {"written_at": int(time.time()) - 600, "rows": content}
            args += [flag, self.put(name, content)]
        ctl = os.path.join(self.d, "ctl")
        if "controls-dir" not in over:
            os.makedirs(ctl, exist_ok=True)
            with open(os.path.join(ctl, "controls-log.jsonl"), "w") as f:
                f.write(json.dumps({"ts": 1, "cmd": "hold", "target": T, "by": "person-b", "reason": "r", "before": None, "after": "x"}) + "\n")
            args += ["--controls-dir", ctl]
        elif over["controls-dir"] is not None:
            args += ["--controls-dir", over["controls-dir"]]
        return args

    def run_it(self, ticket=T, rows=None, lines=None, kv_boom=None, stream_boom=None, opener=True, extra=(), kv=None, **over):
        rows = {T: good_row()} if rows is None else rows
        opn = (lambda by: kv or KV(rows, kv_boom)) if opener else (lambda by: None)
        out = []
        rc = tool().main([ticket] + self.files(**over) + list(extra), out=out.append, opener=opn, reader=lambda: Stream(trail() if lines is None else lines, stream_boom), now=NOW())
        return rc, out

    def field(self, out, name):
        got = [x for x in out if x.split(TAB)[0] == name]
        self.assertEqual(len(got), 1, (name, out))
        return got[0].split(TAB)

    # AP1
    def test_every_field_is_printed_with_its_source(self):
        rc, out = self.run_it()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(out), 10, out)
        self.assertEqual([x.split(TAB)[0] for x in out[:9]], list(FIELDS))
        for x in out[:9]:
            parts = x.split(TAB)
            self.assertEqual(len(parts), 3, x)
            self.assertTrue(parts[1] and parts[1] != "NOT CHECKED", x)
            self.assertRegex(parts[2], r"read 20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ", x)      # the read time (NOW) is in every source
        self.assertEqual(out[9], "fields=9 read=9 not_checked=0")
        self.assertIn("merge_sha=" + SHA, self.field(out, "kv_row")[1])
        self.assertIn("gate0_by=intake gate7_by=merge_tick_run", self.field(out, "kv_row")[1])
        self.assertIn("ledger-fixes.log", self.field(out, "fix_log")[2])

    # AP2
    def test_an_unreadable_source_is_not_checked_on_its_field_and_rc_2(self):
        cases = {
            "KV down": (dict(kv_boom=OSError("down")), "kv_row"),
            "log missing": (dict(**{"fix-log": os.path.join(self.d, "nope.log")}), "fix_log"),
            "facts absent": (dict(**{"gh-facts": os.path.join(self.d, "nope.json")}), "gh_pr_facts"),
            "no KV row": (dict(rows={"9": good_row()}), "kv_row"),
        }
        for name, (kw, fld) in cases.items():
            rc, out = self.run_it(**kw)
            self.assertEqual(rc, 2, (name, out))
            p = self.field(out, fld)
            self.assertEqual(p[1], "NOT CHECKED", (name, out))
            self.assertTrue(p[2].strip() and p[2] != "NOT CHECKED", (name, out))
            # the sources that were readable still print
            for other in ("job_logs", "controls", "notifier_outbox", "headless_watch_log"):
                self.assertNotEqual(self.field(out, other)[1], "NOT CHECKED", (name, other, out))
            n = sum(1 for x in out[:9] if x.split(TAB)[1] == "NOT CHECKED")
            self.assertEqual(out[9], "fields=9 read=%d not_checked=%d" % (9 - n, n), (name, out))
            self.assertFalse(any("PASS" in x for x in out[:9] if x.split(TAB)[1] == "NOT CHECKED"), (name, out))
        rc, out = self.run_it(**{"gh-facts": None, "watch-log": None, "job-log": None, "fix-log": None})
        self.assertEqual(rc, 2, out)
        for f in ("gh_pr_facts", "headless_watch_log", "job_logs", "fix_log"):
            self.assertEqual(self.field(out, f)[1], "NOT CHECKED", out)

    def test_a_pr_that_is_not_merged_does_not_read_as_a_value(self):
        for state in ("open", "closed", None, True):
            rc, out = self.run_it(**{"gh-facts": {"ticket": T, "pr": 77, "pr_state": state, "head_sha": SHA2, "merge_sha": SHA, "merged_at": "x"}})
            self.assertEqual(rc, 2, (state, out))
            self.assertEqual(self.field(out, "gh_pr_facts")[1], "NOT CHECKED", (state, out))

    # READ 1142 (Hawkeye) faults 1 and 2
    def test_the_kv_merge_sha_and_the_github_merge_sha_must_be_the_same(self):
        other = "c" * 40
        rc, out = self.run_it(**{"gh-facts": {"ticket": T, "pr": 77, "pr_state": "merged", "head_sha": SHA2, "merge_sha": other, "merged_at": "2026-12-07T01:00:00Z"}})
        p = self.field(out, "gh_pr_facts")
        self.assertEqual(p[1], "NOT CHECKED", out)
        self.assertIn("merge_sha", p[2])
        self.assertEqual(rc, 2, out)
        rc, out = self.run_it()      # control: the same sha reads
        self.assertEqual(self.field(out, "gh_pr_facts")[1][:5], "pr=77")

    def test_a_log_line_that_only_holds_the_number_inside_a_version_is_not_this_ticket_and_a_failed_last_line_is_not_clean(self):
        rc, out = self.run_it(**{"job-log": "version 1.2231.4 released\n"})
        self.assertEqual(self.field(out, "job_logs")[1], "NOT CHECKED", out)      # 2231 inside 1.2231.4 is not the ticket
        self.assertEqual(rc, 2, out)
        for last in ("ERROR failed ticket 2231 crashed", "ticket 2231 Traceback (most recent call last)", "merge 2231 timed out"):
            rc, out = self.run_it(**{"job-log": "pickup 2231 ok\n" + last + "\n"})
            p = self.field(out, "job_logs")
            self.assertEqual(p[1], "NOT CHECKED", (last, out))
            self.assertIn("failure word", p[2])
            self.assertEqual(rc, 2, out)
            rc, out = self.run_it(**{"watch-log": last + "\n"})
            self.assertEqual(self.field(out, "headless_watch_log")[1], "NOT CHECKED", (last, out))
        rc, out = self.run_it(**{"job-log": "ERROR failed ticket 2231 crashed\nmerge 2231 ok\n"})      # an earlier failure with a good last line shows the last line
        self.assertEqual(self.field(out, "job_logs")[1], "lines=2 last=merge 2231 ok", out)

    def test_the_notifier_export_object_is_read_by_its_rows(self):
        """row 2232 (main red 67f04661): the same notifier file feeds the six-move check, which needs {"written_at", "rows"}; the notifier field counts the rows inside."""
        rows = [{"ticket": T, "status": "sent"}, {"ticket": T, "status": "pending"}, {"ticket": "99", "status": "sent"}]
        rc, out = self.run_it(notifier={"written_at": int(time.time()) - 600, "rows": rows})
        self.assertEqual(self.field(out, "notifier_outbox")[1], "rows=2 sent=1", out)

    # AP3
    def test_a_person_write_in_the_fix_log_is_listed_and_fails_rc_1(self):
        log = "\n".join([fix_line("merge-tick-run"), fix_line("person-a"), fix_line("drift_daily"), fix_line("person-c", row="9")]) + "\n"
        rc, out = self.run_it(**{"fix-log": log})
        self.assertEqual(rc, 1, out)
        p = self.field(out, "fix_log")
        self.assertIn("lines=3 engine=2 person_writes=1", p[1])
        self.assertIn("person write", p[1])
        self.assertIn("by person-a", p[1])
        self.assertNotIn("person-c", p[1])      # a line of another row is not this row's
        lead = "\n".join([fix_line("merge-tick-run"), fix_line("person-d"), fix_line("drift_daily")]) + "\n"
        rc, out = self.run_it(**{"fix-log": lead})
        self.assertEqual(rc, 1, out)
        self.assertIn("by person-d", self.field(out, "fix_log")[1])
        rc, out = self.run_it()
        self.assertEqual(rc, 0, out)
        self.assertIn("person_writes=0", self.field(out, "fix_log")[1])

    def test_a_fix_log_line_of_the_row_without_a_by_is_not_checked(self):
        bad = fix_line("x").replace("by x", "nobody")
        rc, out = self.run_it(**{"fix-log": bad + "\n"})
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.field(out, "fix_log")[1], "NOT CHECKED")

    # AP4
    def test_the_script_reuses_rows_2206_and_2211_and_copies_nothing(self):
        with open(TOOL) as f:
            src = f.read()
        tree = ast.parse(src)
        imported = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imported |= {a.name for a in n.names}
            if isinstance(n, ast.ImportFrom):
                imported |= {(n.module or "") + "." + a.name for a in n.names} | {a.name for a in n.names}
        self.assertIn("v3_acceptance_run", imported)
        self.assertIn("v3_acceptance", imported)
        calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        self.assertIn("v3_acceptance.norm_ticket", calls)
        self.assertIn("v3_acceptance_run.main", calls)
        defs = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        for copied in ("check", "norm_ticket", "_one", "_norm", "_mine", "_board_has", "ledger_events", "card_of", "aps", "open_regular", "load", "too_deep", "safe_line", "engine_stage"):
            self.assertNotIn(copied, defs)
        for word in ("BOARD_SET", "HAND_SOURCES", "PERSON_ROLES", "_DIGITS", "isdigit"):
            self.assertNotIn(word, src.replace("--board-orders", ""))
        # the verdict is the reader's verdict on the same stub events
        m = importlib.import_module("v3_acceptance_run")
        for stages in ((0, 1, 2, 3, 4, 5, 6), (0, 1, 2, 3, 5, 6)):
            ev, bo = trail(stages), orders(stages)
            rc, out = self.run_it(lines=ev, board=bo)
            direct = []
            args = [T] + [x for x in self.files(board=bo) if x]
            want = m.main([T, "--items", self.paths["items.json"], "--board-orders", self.paths["board.json"], "--notifier", self.paths["notifier.json"], "--messages", self.paths["messages.json"]],
                          out=direct.append, opener=lambda by: KV({T: good_row()}), reader=lambda: Stream(ev), now=NOW())
            p = self.field(out, "six_move_check")
            if want == 0:
                self.assertEqual(rc, 0, out)
                self.assertTrue(p[1].startswith("PASS (rc 0)"), p)
            else:
                self.assertEqual(want, 1)
                self.assertEqual(rc, 1, out)
                self.assertTrue(p[1].startswith("FAIL (rc 1)"), p)
            self.assertIn(direct[-1], p[1])      # the reader's own verdict line

    def test_the_ticket_forms_are_the_normalisers(self):
        rc, out = self.run_it(ticket=" #02231 ")
        self.assertEqual(rc, 0, out)

    # AP5
    def test_the_script_is_read_only_and_makes_no_gh_call(self):
        with open(TOOL) as f:
            src = f.read()
        tree = ast.parse(src)
        bad = []
        save_fn = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name == "save"][0]      # the one writer: the atomic --save
        in_save = {id(n) for n in ast.walk(save_fn)}
        for n in ast.walk(tree):
            if id(n) in in_save:
                continue
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in n.names] + ([n.module] if isinstance(n, ast.ImportFrom) and n.module else [])
                bad += [x for x in names if any(w in x for w in ("tick", "back_move", "subprocess", "notifier", "kv_ledger_move", "merge_event", "dume", "gh_facts_collect", "urllib", "socket", "requests")) or x.split(".")[-1] == "move"]
            if isinstance(n, ast.Attribute) and n.attr in ("move", "back_move", "set_p_rank", "write", "put", "create", "update", "delete", "notify", "send", "Popen", "run", "system"):
                bad.append("." + n.attr)
        self.assertEqual(bad, [])
        self.assertIsNone(re.search(r"\bgh (pr|api|issue)\b", src))
        before = sorted(os.listdir(self.d))
        kv = KV({T: good_row()})
        rc, out = self.run_it(kv=kv)
        self.assertEqual(rc, 0, out)
        self.assertEqual(kv.closed, 2)      # once for the evidence, once for the row 2206 reader; closed each time
        files = sorted(os.listdir(self.d))
        self.run_it()
        self.assertEqual(sorted(os.listdir(self.d)), files)      # a second run creates no file
        self.assertTrue(set(before) <= set(files))
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a process was started")):
            rc, out = self.run_it()
        self.assertEqual(rc, 0, out)

    # AP6 (PM ruling): per-stage hours and wall 0-6 from the stage events; the current stage from the row's `entered` (current stage only, never a log); neither = NOT CHECKED
    def entered_row(self, **kw):
        r = good_row()
        r["entered"] = NOW() - 7200
        r.update(kw)
        return {T: r}

    def test_a_row_with_both_events_and_entered_shows_stage_hours_wall_and_the_current_stage(self):
        rc, out = self.run_it(rows=self.entered_row())
        self.assertEqual(rc, 0, out)
        v = self.field(out, "wall_time")[1]
        self.assertTrue(v.startswith("wall_0_to_6=6.0h held 0:1.0h 1:1.0h 2:1.0h 3:1.0h 4:1.0h 5:1.0h; current stage 6 entered "), v)
        self.assertTrue(v.endswith("held so far 2.0h"), v)
        ev = [line(T, None if i == 0 else i - 1, i, i + 1, ts=1700000000 + [0, 1800, 9000, 9000, 20000, 30000, 43200][i]) for i in range(7)]
        rc, out = self.run_it(rows=self.entered_row(), lines=ev)
        self.assertIn("wall_0_to_6=12.0h held 0:0.5h 1:2.0h 2:0.0h 3:3.1h 4:2.8h 5:3.7h; current stage 6", self.field(out, "wall_time")[1])

    def test_a_row_with_entered_only_shows_the_current_stage_and_not_checked_for_the_rest(self):
        for file_time in (1, 1 + 99 * 3600):      # a file time is never used
            for e in os.listdir(self.d):
                os.utime(os.path.join(self.d, e), (file_time, file_time))
            rc, out = self.run_it(rows=self.entered_row(), lines=[])
            v = self.field(out, "wall_time")[1]
            self.assertTrue(v.startswith("wall_0_to_6=NOT CHECKED ("), v)
            self.assertIn("; current stage 6 entered ", v)
            self.assertTrue(v.endswith("held so far 2.0h"), v)

    def test_a_row_with_neither_events_nor_entered_is_not_checked(self):
        gap = [e for e in trail() if '"to": 3' not in e[1].decode()]
        for bad in ([], [line("9", None, 0, 1)], trail()[:3], gap):
            for e in os.listdir(self.d):
                os.utime(os.path.join(self.d, e), (1, 1 + 99 * 3600))
            rc, out = self.run_it(lines=bad)      # good_row has no `entered`
            p = self.field(out, "wall_time")
            self.assertEqual(p[1], "NOT CHECKED", out)
            self.assertIn(rc, (1, 2))
        for entered in (None, True, 0, -5, "x", NOW() + 99999, 1.5):
            rc, out = self.run_it(rows=self.entered_row(entered=entered), lines=[])
            self.assertEqual(self.field(out, "wall_time")[1], "NOT CHECKED", (entered, out))

    def test_a_back_move_keeps_both_the_first_entry_hours_and_the_latest_entered(self):
        ev = trail(stages=(0, 1, 2, 3, 4, 3, 4, 5, 6))
        rc, out = self.run_it(rows=self.entered_row(), lines=ev)
        v = self.field(out, "wall_time")[1]
        self.assertTrue(v.startswith("wall_0_to_6="), v)
        self.assertIn("held 0:1.0h 1:1.0h 2:1.0h 3:1.0h 4:", v)      # the first entry of each stage, a later re-entry of 3 or 4 does not move it
        self.assertTrue(v.endswith("current stage 6 entered " + v.split("entered ")[1]) and "held so far 2.0h" in v, v)

    # AP7
    def test_hostile_ticket_and_row_values_are_not_checked_without_a_crash(self):
        for arg in ("", "-5", "abc", "12;rm", "9" * 100000, "True", "true", "0", "1e3", "٣٣", "12\n13"):
            out = []
            try:
                rc = tool().main([arg] + self.files(), out=out.append, opener=lambda by: KV({T: good_row()}), reader=lambda: Stream(trail()), now=NOW())
            except Exception as e:      # noqa: BLE001  a traceback is the failure this test is for
                self.fail("%r raised %r" % (arg[:20], e))
            self.assertEqual(rc, 2, (arg[:20], out))
            self.assertTrue(out and all("NOT CHECKED" in x for x in out), (arg[:20], out))
            self.assertFalse(any(x.split(TAB)[0] in FIELDS for x in out))
        for row in ("text", ["x"], None, 7, True):
            rc, out = self.run_it(rows={T: row})
            self.assertEqual(rc, 2, (row, out))
            self.assertEqual(self.field(out, "kv_row")[1], "NOT CHECKED", out)
        for bad in ({"pr": True}, {"pr": 10 ** 40}, {"release": ""}, {"gate7": {"merge_sha": "zz", "by": "x"}}, {"gate0": "x"}, {"stage": True}, {"stage": 10 ** 5000}):
            rc, out = self.run_it(rows={T: dict(good_row(), **bad)})
            self.assertEqual(rc, 2, (bad, out))
            self.assertEqual(self.field(out, "kv_row")[1], "NOT CHECKED", (bad, out))
        # a field value can never start a line that looks like a field of its own
        forge = "job 2231 ran fix_log\tforged\n2231 x\rkv_row\tforged\nkv_row\tforged 2231\n2231 \x0bsix\x00\x1b[2Jmove\u0085six_move_check\tPASS\n"
        for name, over in (("job-log", dict(**{"job-log": forge})), ("watch-log", dict(**{"watch-log": forge}))):
            rc, out = self.run_it(**over)
            self.assertEqual(len(out), 10, (name, out))
            self.assertEqual([x.split(TAB)[0] for x in out[:9]], list(FIELDS), (name, out))
            self.assertTrue(all(len(x.split(TAB)) == 3 for x in out[:9]), (name, out))
            self.assertTrue(all(x.isascii() and x.replace(TAB, "").isprintable() for x in out), (name, out))
        log = fix_line("x\nkv_row\tforged\rfix_log\tforged ") + "\n"
        rc, out = self.run_it(**{"fix-log": log})
        self.assertEqual(len(out), 10, out)
        self.assertTrue(all(x.isascii() and x.replace(TAB, "").isprintable() for x in out), out)
        # not json, deep json, a FIFO, a folder, a symlink, an empty path
        deep = "[" * 100000 + "]" * 100000
        fifo = os.path.join(self.d, "fifo")
        os.mkfifo(fifo)
        link = os.path.join(self.d, "link.log")
        os.symlink(self.put("real.log", GOOD_FIX), link)
        for name, over, fld in (("deep", {"gh-facts": deep}, "gh_pr_facts"), ("not json", {"gh-facts": "{nope"}, "gh_pr_facts"), ("fifo", {"fix-log": fifo}, "fix_log"), ("folder", {"fix-log": self.d}, "fix_log"),
                                ("symlink", {"fix-log": link}, "fix_log"), ("empty path", {"job-log": ""}, "job_logs"), ("deep notifier", {"notifier": deep}, "notifier_outbox"), ("object notifier", {"notifier": {"a": 1}}, "notifier_outbox")):
            try:
                rc, out = self.run_it(**over)
            except Exception as e:      # noqa: BLE001
                self.fail("%s raised %r" % (name, e))
            self.assertEqual(rc, 2, (name, out))
            self.assertEqual(self.field(out, fld)[1], "NOT CHECKED", (name, out))

    # AP8
    def test_a_failed_save_keeps_the_old_file_and_no_flag_writes_nothing(self):
        before = sorted(os.listdir(self.d))
        rc, out = self.run_it()
        self.assertEqual(rc, 0)
        made = sorted(set(os.listdir(self.d)) - set(before))
        dest_dir = os.path.join(self.d, "out")
        os.mkdir(dest_dir)
        dest = os.path.join(dest_dir, "evidence.txt")
        rc, out = self.run_it(extra=["--save", dest])
        self.assertEqual(rc, 0, out)
        with open(dest) as f:
            self.assertEqual(f.read(), "\n".join(out) + "\n")
        self.assertEqual(os.listdir(dest_dir), ["evidence.txt"])
        with open(dest, "rb") as f:
            old = f.read()
        mtime = os.stat(dest).st_mtime_ns
        with mock.patch("os.replace", side_effect=OSError("read-only")):
            rc, out = self.run_it(extra=["--save", dest], **{"fix-log": fix_line("person-a") + "\n"})
        self.assertEqual(rc, 2, out)
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), old)
        self.assertEqual(os.stat(dest).st_mtime_ns, mtime)
        self.assertEqual(os.listdir(dest_dir), ["evidence.txt"])      # no temp file
        with mock.patch("os.fsync", side_effect=OSError("disk")):
            rc, out = self.run_it(extra=["--save", dest])
        self.assertEqual(rc, 2, out)
        self.assertEqual(os.listdir(dest_dir), ["evidence.txt"])
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), old)
        # path traps: a folder, a symlink, an empty path, a missing folder
        link = os.path.join(self.d, "save-link")
        os.symlink(dest, link)
        for name, p in (("folder", dest_dir), ("symlink", link), ("empty", ""), ("missing folder", os.path.join(self.d, "no", "x.txt"))):
            rc, out = self.run_it(extra=["--save", p])
            self.assertEqual(rc, 2, (name, out))
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), old, name)
        self.assertEqual(sorted(os.listdir(dest_dir)), ["evidence.txt"])
        # no flag: nothing is written anywhere in the folder
        snap = sorted(os.listdir(self.d))
        self.run_it()
        self.assertEqual(sorted(os.listdir(self.d)), snap)


if __name__ == "__main__":
    unittest.main()
