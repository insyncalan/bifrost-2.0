"""Row N15a (goal G11): `tools/keeper_off.py --observe` writes a read-only record of the nine runbook steps for a tower where Keeper is already off,
`--check-record PATH` says which steps are accounted for, docs/keeper-off-run.md has the owner-run procedure.
Every outside action goes through a fake env: the tests touch no crontab, no state file of the tower, no verifier, no cutover."""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import keeper_off as k  # noqa: E402
import keeper_off_env  # noqa: E402

LOG = "\n".join(f"abc{i} Row {i}: {t}" for i, t in enumerate(["W9-4a daily_cut", "W9-4b poller", "W9-4c intake", "W9-4i board writer"]))
CRON = "\n".join(["#PAUSED-23-11-x * * * * * cd ~/wo && keeper.py once",
                  "#STOPPED-SQLITE-01-12 3-58/5 * * * * flock -n f.lock ~/bifrost-shadow-v2/run-feed.sh >>feed.out 2>&1",
                  "#STOPPED-SQLITE-01-12 3-58/5 * * * * flock -n g.lock ~/bifrost-shadow-v2/run-feed-clark.sh >>feed-clark.out 2>&1",
                  "*/15 * * * * cd ~/bifrost && python3 bifrost_feed.py >>feed.log 2>&1"])
WRITERS = ("write_file", "save_record", "restore_cron_line", "stop_board_writes", "retire_invariants", "move_test_ticket", "cutover", "cutover_kv", "restore_keeper_state", "retire_keeper_state")


class FakeEnv:
    """Readers answer from the options; every writer records itself in `writes` (the tests assert it stays empty)."""

    def __init__(self, state, **o):
        self.state, self.writes, self.calls = state, [], []
        self.inside, self.retired = state + "/dume-keeper-inside.json", state + "/ledger-verify-retired.txt"
        self.files = o.get("files", {self.inside: json.dumps({"enabled": False}), self.retired: "hand-made"})
        self.git, self.cron = o.get("git", LOG), o.get("cron", CRON)
        self.ps, self.mt = o.get("ps", ""), o.get("mt", (100, 100))
        self.verifier = o.get("verifier", {"exit": 0, "failing": []})
        self.drift, self.shadow = o.get("drift", {"not_checked": []}), o.get("shadow", {"exit": 0})
        self.boom = o.get("boom")

    def _c(self, name):
        self.calls.append(name)
        if self.boom and self.boom[0] == name:
            raise self.boom[1]

    def now(self): return "03-12 10:00 Dubai"
    def git_log(self): self._c("git_log"); return self.git
    def crontab(self): self._c("crontab"); return self.cron
    def exists(self, p): self._c("exists"); return p in self.files
    def read_file(self, p): self._c("read_file"); return self.files[p]
    def ps_keeper(self): self._c("ps_keeper"); return self.ps
    def keeper_state_mtimes(self): self._c("keeper_state_mtimes"); return self.mt
    def run_verifier(self): self._c("run_verifier"); return self.verifier
    def drift_check(self): self._c("drift_check"); return self.drift
    def shadow_daily(self): self._c("shadow_daily"); return self.shadow
    def load_record(self): self._c("load_record"); return {}


def _writer(name):
    def f(self, *a, **kw):
        self.writes.append(name)
    return f


for _w in WRITERS:
    setattr(FakeEnv, _w, _writer(_w))


def run_main(argv, env=None):
    out = io.StringIO()
    called = []

    def factory(n):
        called.append(n)
        return env

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = k.main(argv, env_factory=factory)
    return code, out.getvalue(), called


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.dir = self._t.name
        self.env = FakeEnv(self.dir)

    def obs(self, *extra):
        return ["--observe", "--ts", "7", "--expect", "5", "--kv", "--state-dir", self.dir, *extra]

    def record(self, ts=7):
        p = Path(self.dir) / f"keeper-off-record-observed-{ts}.jsonl"
        return [json.loads(ln) for ln in p.read_text().splitlines()]


class Observe(Base):
    def test_writes_one_record_with_nine_steps_and_nothing_else(self):
        before = sorted(os.listdir(self.dir))
        code, out, _ = run_main(self.obs(), self.env)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(before + ["keeper-off-record-observed-7.jsonl"]))
        rec = self.record()
        self.assertEqual([r["step"] for r in rec], list("ABCDEFGHI"))
        for r in rec:
            self.assertEqual(sorted(r["result"]), ["command", "seen", "status", "time"])
            self.assertEqual(r["result"]["time"], "03-12 10:00 Dubai")
        self.assertEqual([r["result"]["status"] for r in rec], ["ok", "ok", "ok", "not_run", "ok", "not_run", "ok", "ok", "not_run"])
        self.assertEqual(self.env.writes, [])
        # the tower files are untouched
        self.assertEqual(self.env.files[self.env.inside], json.dumps({"enabled": False}))
        # a second run on the same ts is refused, the file stays as it was
        path = Path(self.dir) / "keeper-off-record-observed-7.jsonl"
        was = path.read_text()
        code, out, _ = run_main(self.obs(), self.env)
        self.assertEqual(code, 2)
        self.assertIn(f"keeper_off: REFUSED: {path} exists; nothing was run.", out)
        self.assertEqual(path.read_text(), was)
        self.assertEqual(self.env.writes, [])

    def test_exit_codes_and_no_early_stop(self):
        cases = [
            ({}, 0),
            ({"drift": {"not_checked": ["exit 1: x"]}}, 2),
            ({"git": "abc nothing"}, 1),
            ({"git": "abc nothing", "drift": {"not_checked": ["exit 1: x"]}}, 1),
            ({"cron": "* * * * * keeper.py once\n" + CRON}, 1),
        ]
        for i, (opts, want) in enumerate(cases):
            with self.subTest(i=i):
                env = FakeEnv(self.dir, **opts)
                code, out, _ = run_main(["--observe", "--ts", str(100 + i), "--expect", "5", "--kv", "--state-dir", self.dir], env)
                self.assertEqual(code, want, out)
                rec = self.record(100 + i)
                self.assertEqual([r["step"] for r in rec], list("ABCDEFGHI"))
                self.assertEqual(env.writes, [])
        # a step that raises is not_checked and the later steps still run
        env = FakeEnv(self.dir, boom=("crontab", OSError("no crontab")))
        code, out, _ = run_main(["--observe", "--ts", "200", "--expect", "5", "--kv", "--state-dir", self.dir], env)
        self.assertEqual(code, 2)
        rec = {r["step"]: r["result"] for r in self.record(200)}
        self.assertEqual(rec["B"]["status"], "not_checked")
        self.assertEqual(rec["C"]["status"], "not_checked")
        self.assertEqual(rec["H"]["status"], "ok")


class Gate(Base):
    def test_observe_refuses_go_rollback_run_db_and_needs_ts_expect_kv(self):
        for extra in (["--go", "text"], ["--rollback"], ["--run"], ["--db", "l.sqlite"]):
            with self.subTest(extra=extra):
                code, out, called = run_main(self.obs(*extra), self.env)
                self.assertEqual(code, 2)
                self.assertIn("keeper_off: REFUSED: --observe is read only and does not take --go, --rollback, --run or --db; nothing was run.", out)
                self.assertEqual(called, [])
                self.assertEqual(os.listdir(self.dir), [])
        full = ["--observe", "--ts", "7", "--expect", "5", "--kv"]
        for drop in (["--ts", "7"], ["--expect", "5"], ["--kv"]):
            argv = list(full)
            for d in drop:
                argv.remove(d)
            with self.subTest(drop=drop):
                code, out, called = run_main(argv + ["--state-dir", self.dir], self.env)
                self.assertEqual(code, 2)
                self.assertIn("keeper_off: NOT CHECKED: --observe needs --ts N, --expect N and --kv; nothing was run.", out)
                self.assertEqual(called, [])
                self.assertEqual(os.listdir(self.dir), [])
        # without the flag the dry plan is as on main
        code, out, called = run_main([], self.env)
        self.assertEqual((code, called), (0, []))
        self.assertEqual(out, k.plan_text() + "\n")
        self.assertEqual(hashlib.sha256(out.encode()).hexdigest(), "15aaf388b11abc1c563138ce6ffe907b7b9b300f123e86772f710487a20a2554")
        # existing flags behave as on main
        code, out, _ = run_main(["--run", "--ts", "1"], self.env)
        self.assertEqual((code, out.strip()), (2, "keeper_off: NOT CHECKED: the real adapters need --run with --expect N and --ts N; nothing was run."))
        code, out, _ = run_main(["--go", "x", "--expect", "1", "--ts", "1"], self.env)
        self.assertEqual(code, 2)
        self.assertIn("--go and --rollback need --kv", out)


class Steps(Base):
    def one(self, step, **opts):
        env = FakeEnv(self.dir, **opts)
        res = k.observe(env, self.dir, 5, 7)
        self.assertEqual(env.writes, [])
        return res[step], env

    def test_a_reads_the_four_blockers(self):
        r, _ = self.one("A")
        self.assertEqual(r["status"], "ok")
        r, _ = self.one("A", git="abc W9-4a only")
        self.assertEqual(r["status"], "refused")
        self.assertIn("W9-4b", r["seen"])
        real = k._a(FakeEnv(self.dir, git="abc W9-4a only"), {})
        self.assertEqual((r["status"], r["seen"]), (real["status"], real["seen"]))

    def test_b_keeper_lines_all_commented_is_ok(self):
        r, env = self.one("B")
        self.assertEqual((r["status"], r["seen"]), ("ok", "paused: 1 keeper.py lines, all commented"))
        r, _ = self.one("B", cron="#a keeper.py x\n  #b keeper.py y\n* * * * * other")
        self.assertEqual((r["status"], r["seen"]), ("ok", "paused: 2 keeper.py lines, all commented"))
        r, _ = self.one("B", cron="#a keeper.py x\n5 * * * * cd w && keeper.py once")
        self.assertEqual(r["status"], "refused")
        self.assertIn("5 * * * * cd w && keeper.py once", r["seen"])
        r, _ = self.one("B", cron="* * * * * other")
        self.assertEqual(r["status"], "not_checked")
        self.assertNotIn("write_file", env.calls)

    def test_c_reads_the_live_feed_line_not_the_retired_v2_lines(self):
        r, _ = self.one("C")
        self.assertEqual(r["status"], "ok")
        self.assertIn("python3 bifrost_feed.py", r["seen"])
        self.assertIn("feed log not read", r["seen"])
        only_v2 = "\n".join(CRON.splitlines()[:3]) + "\n#*/15 * * * * python3 bifrost_feed.py"
        r, env = self.one("C", cron=only_v2)
        self.assertEqual(r["status"], "not_checked")
        self.assertIn("no live bifrost_feed.py line", r["seen"])
        v2_live = "3-58/5 * * * * flock -n f.lock ~/bifrost-shadow-v2/run-feed.sh >>feed.out 2>&1"
        r, _ = self.one("C", cron=v2_live)
        self.assertEqual(r["status"], "not_checked")

    def test_d_and_f_are_not_run_and_call_no_cutover(self):
        res = k.observe(env := FakeEnv(self.dir), self.dir, 5, 7)
        why = "done 29-11 by hand on the tower (docs/plan-v2.0.md W9-3, tower fact), the cutover is never run again by this mode"
        for s in "DF":
            self.assertEqual(res[s]["status"], "not_run")
            self.assertIn(why, res[s]["seen"])
        self.assertEqual([c for c in env.calls if c.startswith("cutover")], [])
        self.assertEqual(env.writes, [])

    def test_e_reads_off_switch_ps_and_mtimes_and_writes_nothing(self):
        r, env = self.one("E")
        self.assertEqual(r["status"], "ok")
        off, on = json.dumps({"enabled": False}), json.dumps({"enabled": True})
        bad = {
            "unreadable": ({"files": {}}, "dume-keeper-inside.json"),
            "not json": ({"files": {FakeEnv(self.dir).inside: "{{"}}, "dume-keeper-inside.json"),
            "enabled true": ({"files": {FakeEnv(self.dir).inside: on}}, "enabled True"),
            "enabled missing": ({"files": {FakeEnv(self.dir).inside: "{}"}}, "enabled None"),
            "ps": ({"ps": "python3 keeper.py once"}, "keeper.py"),
            "mtimes": ({"mt": (100, 160)}, "100"),
        }
        for name, (opts, word) in bad.items():
            with self.subTest(name):
                r, env = self.one("E", **opts)
                self.assertEqual(r["status"], "not_checked")
                self.assertIn(word, r["seen"])
                self.assertEqual(env.writes, [])
        r, env = self.one("E", files={FakeEnv(self.dir).inside: off})
        self.assertIn("mtimes 100, 100", r["seen"])
        self.assertNotIn("write_file", env.calls)

    def test_g_needs_the_retired_file_and_a_clean_verifier(self):
        r, env = self.one("G")
        self.assertEqual(r["status"], "ok")
        self.assertIn("run_verifier", env.calls)
        r, env = self.one("G", files={})
        self.assertEqual(r["status"], "not_checked")
        self.assertIn("ledger-verify-retired.txt", r["seen"])
        self.assertNotIn("run_verifier", env.calls)
        r, _ = self.one("G", verifier={"exit": 1, "failing": ["I7"]})
        self.assertEqual(r["status"], "not_checked")
        self.assertIn("I7", r["seen"])
        r, _ = self.one("G", verifier={"exit": 1, "failing": []})
        self.assertEqual(r["status"], "not_checked")
        r, env = self.one("G")
        self.assertNotIn("retire_invariants", env.calls)

    def test_h_reads_drift_and_moves_no_ticket_and_i_is_not_run(self):
        r, env = self.one("H", shadow={"exit": 3})
        self.assertEqual(r["status"], "ok")
        self.assertIn("3", r["seen"])
        self.assertIn("test ticket not moved: a ledger write, only under --go", r["seen"])
        self.assertNotIn("move_test_ticket", env.calls)
        r, _ = self.one("H", drift={"not_checked": ["exit 1: x"]})
        self.assertEqual(r["status"], "not_checked")
        r, _ = self.one("I")
        self.assertEqual(r["status"], "not_run")
        self.assertIn("rollback is never observed", r["seen"])


def rec_lines(*pairs):
    return "".join(json.dumps({"step": s, "result": r}) + "\n" for s, r in pairs)


def res(status, seen="x"):
    return {"status": status, "seen": seen, "command": "c", "time": "t"}


class Check(Base):
    def check(self, text):
        p = Path(self.dir) / "rec.jsonl"
        p.write_text(text)
        return run_main(["--check-record", str(p)])[:2]

    def test_check_record_counts_accounted_and_open_steps(self):
        text = rec_lines(("A", res("ok", "a")), ("B", res("not_checked", "b1")), ("B", res("ok", "b2")), ("C", res("not_checked", "c")),
                         ("D", res("not_run", "reason")), ("E", res("refused", "e")), ("E2", res("ok", "e2")), ("F", res("already_applied", "f")),
                         ("G", res("started", "g")))
        code, out = self.check(text)
        self.assertEqual(code, 2)
        lines = out.splitlines()
        self.assertIn("A: ok | a", lines)
        self.assertIn("B: ok | b2", lines)
        self.assertIn("C: not_checked | c", lines)
        self.assertIn("D: not_run | reason", lines)
        self.assertIn("H: missing", lines)
        self.assertIn("I: missing", lines)
        self.assertTrue(any(ln.startswith("E2: ") for ln in lines))
        self.assertEqual(lines[-1], "keeper_off: record rec.jsonl: accounted 3 of 9, open: C,E,F,G,H,I")
        full = rec_lines(*[(s, res("ok")) for s in "ABCEG"], *[(s, res("not_run", "why")) for s in "DFI"], ("H", res("ok")))
        code, out = self.check(full)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[-1], "keeper_off: record rec.jsonl: accounted 9 of 9, open: none")
        code, out = self.check(rec_lines(*[(s, res("ok")) for s in "ABCDEFGH"], ("I", res("not_run", ""))))
        self.assertEqual(code, 2)
        self.assertTrue(out.splitlines()[-1].endswith("accounted 8 of 9, open: I"))
        # an observed record round trip
        run_main(["--observe", "--ts", "9", "--expect", "5", "--kv", "--state-dir", self.dir], self.env)
        code, out, _ = run_main(["--check-record", f"{self.dir}/keeper-off-record-observed-9.jsonl"])
        self.assertEqual(code, 0, out)


class Hostile(Base):
    def reason(self, path):
        code, out, _ = run_main(["--check-record", str(path)])
        self.assertEqual(code, 2, out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(out.startswith("keeper_off: NOT CHECKED: "), out)
        self.assertNotIn("Traceback", out)
        return out

    def test_bad_record_files_are_not_checked_not_a_traceback(self):
        d = Path(self.dir)
        self.reason(d / "missing.jsonl")
        self.reason(d)
        fifo = d / "fifo"
        os.mkfifo(fifo)
        self.reason(fifo)
        good = d / "good.jsonl"
        good.write_text(rec_lines(("A", res("ok"))))
        link = d / "link.jsonl"
        link.symlink_to(good)
        self.reason(link)
        big = d / "big.jsonl"
        with open(big, "wb") as f:
            f.truncate(70 * 1024 * 1024)
        self.reason(big)
        bad = {
            "utf8": b'{"step": "A", "result": {"status": "ok", "seen": "\xff"}}\n',
            "nan": b'{"step": "A", "result": {"status": "ok", "seen": NaN}}\n',
            "deep": b'{"step": "A", "result": {"status": "ok", "seen": ' + b"[" * 150 + b"]" * 150 + b"}}\n",
            "recursion": b"[" * 200000 + b"\n",
            "step not str": b'{"step": 5, "result": {"status": "ok", "seen": "x"}}\n',
            "not json": b"nope\n",
            "result not dict": b'{"step": "A", "result": 3}\n',
            "status not str": b'{"step": "A", "result": {"status": 3, "seen": "x"}}\n',
        }
        for name, body in bad.items():
            with self.subTest(name):
                p = d / f"{name.replace(' ', '_')}.jsonl"
                p.write_bytes(body)
                self.reason(p)
        # a lone surrogate and a control character in `seen` are escaped on print
        p = d / "esc.jsonl"
        p.write_bytes(
            b'{"step": "A", "result": {"status": "ok", "seen": "a\\ud800b\\u001b[31mc", "command": "c", "time": "t"}}\n')
        code, out, _ = run_main(["--check-record", str(p)])
        out.encode("utf-8")  # must not raise
        self.assertNotIn("\x1b", out)
        self.assertIn("A: ok | a\\ud800b\\x1b[31mc", out)
        # the interrupt and exit signals propagate
        for exc in (KeyboardInterrupt, SystemExit):
            with mock.patch.object(keeper_off_env, "safe_read_text", side_effect=exc):
                with self.assertRaises(exc):
                    run_main(["--check-record", str(good)])
        env = FakeEnv(self.dir, boom=("git_log", KeyboardInterrupt()))
        with self.assertRaises(KeyboardInterrupt):
            k.observe(env, self.dir, 5, 7)

    def test_observe_reads_of_the_inside_file_are_safe(self):
        d = Path(self.dir)
        target = d / "real.json"
        target.write_text(json.dumps({"enabled": False}))
        fs = keeper_off_env.ObserveFs(self.dir)
        (d / "dume-keeper-inside.json").symlink_to(target)
        with self.assertRaises(OSError):
            fs.read(str(d / "dume-keeper-inside.json"))
        for w in ("write_new", "replace", "append"):
            with self.assertRaises(PermissionError):
                getattr(fs, w)(str(d / "x"), "t")
        with self.assertRaises(PermissionError):
            fs.rename(str(d / "a"), str(d / "b"))


class Doc(unittest.TestCase):
    def test_run_sheet_has_the_owner_run_procedure(self):
        text = (REPO / "docs" / "keeper-off-run.md").read_text()
        self.assertIn("## Observe and check the record (owner-run)", text)
        sec = text.split("## Observe and check the record (owner-run)", 1)[1].split("\n## ", 1)[0]
        for part in ("Preconditions", "Who types what", "What each observed step means", "What is not run, and why"):
            self.assertIn(part, sec)
        self.assertIn("python3 tools/keeper_off.py --observe --kv --ts TS --expect N --state-dir ~/wo/state", sec)
        self.assertIn("python3 tools/keeper_off.py --check-record ~/wo/state/keeper-off-record-observed-TS.jsonl", sec)
        for w in ("git fetch origin main", "not_run", "ledger-verify-retired.txt", "docs/plan-v2.0.md", "NOT CHECKED", "nobody types `--go` or `--rollback`"):
            self.assertIn(w, sec)
        self.assertIn("a real `--go` run is the owner's separate decision", sec)
        self.assertIn("E `not_checked`, F `already_applied` (exit 2)", sec)
        self.assertIn("switched off by hand on 29-11", sec)


if __name__ == "__main__":
    unittest.main()
