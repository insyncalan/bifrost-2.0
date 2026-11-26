"""D5 (22-11): Keeper's polling inside the Dum-E consumer. Mocked: no network, no gh, no NATS, temp files only.
Run: cd ~/wo && venv/bin/python -W ignore -m unittest tests.test_keeper_inside_dume_22_11"""
import asyncio, fcntl, json, os, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
T = tempfile.mkdtemp()
for k, v in dict(DUME_KEEPER_SWITCH="/sw.json", DUME_KEEPER_RESULT="/res.json", DUME_KEEPER_LOCK="/k.lock", DUME_KEEPER_OWN_LOCK="/ki.lock", DUME_KEEPER_LOG="/dk.log", KEEPER_BUCKET_LOG="/b.log", KEEPER_ROUTER_CACHE="/c.json", DUME_AUDIT="/a.jsonl").items(): os.environ[k] = T + v
import dume_keeper_poll as P
WO = os.path.join(os.path.expanduser("~"), "wo")
def src(fn): return open(os.path.join(WO, fn)).read()
def sw(v):
    if v is None:
        try: os.remove(P.switch_file())
        except OSError: pass
    else: open(P.switch_file(), "w").write(v if isinstance(v, str) else json.dumps(v))
class FakeKeeper:
    def __init__(s, out=None, exc=None): s.out, s.exc, s.n = out, exc, 0
    async def run_once(s):
        s.n += 1
        if s.exc: raise s.exc
        print(json.dumps(s.out))
class Switch(unittest.TestCase):
    def tearDown(s): sw(None)
    def test_default_off_missing_file(s): sw(None); s.assertFalse(P.enabled())
    def test_off_values(s):
        for v in ('{"enabled": false}', '{"enabled": "true"}', '{"enabled": 1}', "{}", "not json", "[]", '{"enabled": null}'):
            sw(v); s.assertFalse(P.enabled(), v)
    def test_on_only_for_true(s): sw({"enabled": True}); s.assertTrue(P.enabled())
    def test_start_off_does_nothing(s):
        sw({"enabled": False}); fk = FakeKeeper(dict(x=1))
        try: os.remove(P.result_file())
        except OSError: pass
        s.assertIsNone(P.start(fk)); time.sleep(0.05); s.assertEqual(fk.n, 0); s.assertFalse(os.path.exists(P.result_file()))
    def test_finish_none_is_fine(s): P.finish(None)
    def test_switch_off_takes_no_keeper_lock(s):   # 23-11: the cron Keeper must never starve; OFF = the consumer never opens or holds keeper.lock
        sw({"enabled": False}); P.start(FakeKeeper(dict(x=1))); time.sleep(0.05)
        with open(P.lock_file(), "a") as lk: fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
class Cycle(unittest.TestCase):
    def setUp(s):
        for f in (P.result_file(),):
            try: os.remove(f)
            except OSError: pass
    def test_ok_cycle_saved_and_stdout_captured(s):
        fk = FakeKeeper(dict(events304=2, events200=0, writes=0, calls_err=0)); r = asyncio.run(P.run_cycle(fk))
        s.assertTrue(r["ok"]); s.assertEqual(r["out"]["events304"], 2); s.assertEqual(fk.n, 1)
        d = P.last_result(); s.assertEqual(d["out"], r["out"]); s.assertLess(d["age_s"], 5)
    def test_calls_err_is_not_ok(s):
        r = asyncio.run(P.run_cycle(FakeKeeper(dict(calls_err=1)))); s.assertFalse(r["ok"]); s.assertEqual(r["out"]["calls_err"], 1)
    def test_exception_recorded_never_raised(s):
        r = asyncio.run(P.run_cycle(FakeKeeper(exc=RuntimeError("not checked: boom")))); s.assertFalse(r["ok"]); s.assertIn("not checked: boom", r["err"]); s.assertIn("not checked", json.dumps(P.last_result()))
    def test_busy_lock_skips_and_never_runs_keeper(s):
        lk = open(P.own_lock_file(), "a"); fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fk = FakeKeeper(dict(x=1)); r = asyncio.run(P.run_cycle(fk)); s.assertEqual(fk.n, 0); s.assertIn("busy", r["skipped"]); s.assertFalse(r["ok"])
        finally: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
    def test_cron_keeper_lock_does_not_skip_the_cycle(s):   # 23-11: keeper.lock is for the write only; a held keeper.lock never stops the read cycle
        lk = open(P.lock_file(), "a"); fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fk = FakeKeeper(dict(events304=1, calls_err=0)); r = asyncio.run(P.run_cycle(fk)); s.assertEqual(fk.n, 1); s.assertTrue(r["ok"])
        finally: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
    def test_write_takes_keeper_lock_only_briefly(s):
        class K:
            saved = []
            def save(s2, x): s2.saved.append(x)
        calls = []
        class FK(FakeKeeper):
            async def run_once(s2):
                lk = open(P.lock_file(), "a"); fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB); fcntl.flock(lk, fcntl.LOCK_UN); lk.close()   # free while the cycle reads
                s2.save("st"); calls.append(1); print(json.dumps(s2.out))
        fk = FK(dict(calls_err=0)); fk.saved = []; fk.save = lambda x: fk.saved.append(x)
        r = asyncio.run(P.run_cycle(fk)); s.assertTrue(r["ok"]); s.assertEqual(fk.saved, ["st"])
        lk = open(P.lock_file(), "a"); fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB); lk.close()   # and free afterwards
    def test_write_waits_then_fails_when_cron_holds_keeper_lock(s):
        lk = open(P.lock_file(), "a"); fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with s.assertRaises(RuntimeError):
                with P.WriteLock(wait=0.2): pass
        finally: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
    def test_lock_released_after_cycle(s):
        asyncio.run(P.run_cycle(FakeKeeper(dict(x=1)))); lk = open(P.own_lock_file(), "a"); fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB); lk.close()
    def test_start_on_runs_in_thread_and_writes_result(s):
        sw({"enabled": True}); fk = FakeKeeper(dict(events304=1, calls_err=0)); t = P.start(fk); s.assertIsInstance(t, threading.Thread); P.finish(t, 10)
        s.assertEqual(fk.n, 1); s.assertTrue(P.last_result()["ok"]); sw(None)
    def test_last_result_missing_is_none(s): s.assertIsNone(P.last_result())
class Wiring(unittest.TestCase):
    def test_poll_module_has_no_gh_or_subprocess(s):
        import ast; tree = ast.parse(src("dume_keeper_poll.py")); names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import): names |= {a.name for a in n.names}
            if isinstance(n, ast.ImportFrom): names.add(n.module)
            if isinstance(n, ast.Attribute): names.add(n.attr)
            if isinstance(n, ast.Constant) and n.value == "gh": names.add("gh-literal")
        for w in ("subprocess", "gh_raw", "gh-literal", "requests", "urllib", "nats"): s.assertNotIn(w, names)
    def test_ledger_writes_only_through_guard(s):
        code = src("dume_keeper_poll.py"); s.assertNotIn(".put(", code); s.assertNotIn(".update(", code); s.assertNotIn(".create(", code)
    def test_keeper_hook_default_path_unchanged(s):
        k = src("keeper.py"); s.assertIn("import dume_keeper_poll", k); s.assertIn("else: await run_once()", k); s.assertIn("except Exception: inside = False", k)
        s.assertNotIn("subprocess", "\n".join(l for l in k.splitlines() if not l.strip().startswith("#")))
    def test_keeper_once_switch_off_runs_keeper(s):
        import keeper; calls = []
        async def ro(): calls.append(1)
        old = (keeper.run_once, sys.argv); keeper.run_once = ro; sys.argv = ["keeper.py", "once"]
        try: sw({"enabled": False}); asyncio.run(keeper.main())
        finally: keeper.run_once, sys.argv = old; sw(None)
        s.assertEqual(calls, [1])
    def test_keeper_once_switch_on_only_reads(s):
        import keeper, io, contextlib; calls = []
        async def ro(): calls.append(1)
        old = (keeper.run_once, sys.argv); keeper.run_once = ro; sys.argv = ["keeper.py", "once"]
        asyncio.run(P.run_cycle(FakeKeeper(dict(events304=1, calls_err=0)))); sw({"enabled": True}); buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf): asyncio.run(keeper.main())
        finally: keeper.run_once, sys.argv = old; sw(None)
        s.assertEqual(calls, []); s.assertEqual(json.loads(buf.getvalue())["out"]["events304"], 1)
    def test_keeper_once_switch_on_no_result_prints_null(s):
        import keeper, io, contextlib
        try: os.remove(P.result_file())
        except OSError: pass
        old = sys.argv; sys.argv = ["keeper.py", "once"]; sw({"enabled": True}); buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf): asyncio.run(keeper.main())
        finally: sys.argv = old; sw(None)
        s.assertEqual(buf.getvalue().strip(), "null")
    def test_consumer_hook_is_gated_and_only_in_main_block(s):
        c = src("dume_consumer.py"); s.assertIn("import dume_keeper_poll as _kp; kt = _kp.start()", c); s.assertIn("if kt is not None: _kp.finish(kt)", c)
        head, _, tail = c.partition('if __name__ == "__main__":'); s.assertNotIn("dume_keeper_poll", head); s.assertIn("except Exception as e: kt = None", tail)
    def test_consumer_import_does_not_load_keeper(s):
        import importlib; sys.modules.pop("dume_consumer", None); importlib.import_module("dume_consumer"); s.assertTrue(hasattr(sys.modules["dume_consumer"], "loop"))
    def test_shipped_switch_file_is_valid_on_or_off(s):   # 23-11: passes with the switch on or off (Dum-E is the only Keeper once proven)
        p = os.path.join(WO, "state", "dume-keeper-inside.json")
        if os.path.exists(p): s.assertIn(json.load(open(p)).get("enabled"), (True, False))
    def test_dry_tool_is_get_only(s):
        d = src("dry_keeper_inside.py"); s.assertIn("REFUSES a non-GET", d); s.assertIn("ledger_guard.write = fake_write", d); s.assertIn("keeper.enqueue_issue_refresh = fake_enq", d)
if __name__ == "__main__": unittest.main()
