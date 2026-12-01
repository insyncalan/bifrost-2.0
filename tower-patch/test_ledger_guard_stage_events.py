"""ledger_guard_stage_events.patch (row 1879 AP4): the write publishes ONE stage event after a successful write; a failure never fails the write and leaves a FLAGGED line.
The base is fixtures/ledger_guard.live-01-12.py (live copy, sha256 below). The patch is applied to a temp copy with plain `patch -p1`; the pure module is engine/bifrost/stage_events.py (copied next to it on the tower as stage_events.py). No bucket, no network: a fake KV and a fake stream."""
import asyncio, hashlib, importlib, json, os, py_compile, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); FIX = os.path.join(HERE, "fixtures", "ledger_guard.live-01-12.py"); PATCH = os.path.join(HERE, "ledger_guard_stage_events.patch")
ENGINE = os.path.join(HERE, "..", "engine", "bifrost", "stage_events.py")
LIVE_SHA = "9af0cd6053f7ef002c0acb860d152963ce606c6b920ce1cadf812d17ac7bcd84"
HAVE_PATCH = shutil.which("patch") is not None


class Val:
    def __init__(self, v, r): self.value, self.revision = v, r


class KV:
    def __init__(self, rows=None, fail_get=False):
        self.d, self.rev, self.fail_get = {k: json.dumps(v).encode() for k, v in (rows or {}).items()}, 10, fail_get
    async def get(self, k):
        if self.fail_get: raise ConnectionError("down")
        return Val(self.d[k], self.rev)
    async def _w(self, k, v): self.rev += 1; self.d[k] = v; return self.rev
    async def update(self, k, v, last=None): return await self._w(k, v)
    async def create(self, k, v): return await self._w(k, v)
    async def put(self, k, v): return await self._w(k, v)


class Stream:
    def __init__(self, fail=False): self.msgs, self.ids, self.fail = [], set(), fail
    async def append(self, subject, payload, msg_id):
        if self.fail: raise ConnectionError("down")
        if msg_id in self.ids: return False
        self.ids.add(msg_id); self.msgs.append((subject, json.loads(payload))); return True


@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Apply(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True)
        self.f = os.path.join(self.d, "ledger_guard.py"); shutil.copy(FIX, self.f); shutil.copy(ENGINE, os.path.join(self.d, "stage_events.py"))

    def apply(self, *extra): return subprocess.run(["patch", "-p1", *extra], cwd=self.d, stdin=open(PATCH), capture_output=True, text=True)

    def test_fixture_is_the_live_copy(self): self.assertEqual(hashlib.sha256(open(FIX, "rb").read()).hexdigest(), LIVE_SHA)

    def test_applies_plain_no_fuzz_no_offset_compiles_and_reverses_to_the_live_bytes(self):
        r = self.apply(); out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        for w in ("fuzz", "offset", "rej"): self.assertNotIn(w, out.lower())
        py_compile.compile(self.f, cfile=os.path.join(self.d, "x.pyc"), doraise=True)
        r = self.apply("-R"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(hashlib.sha256(open(self.f, "rb").read()).hexdigest(), LIVE_SHA)


@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class TheWrite(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d = tempfile.mkdtemp(); f = os.path.join(c.d, "ledger_guard.py"); shutil.copy(FIX, f); shutil.copy(ENGINE, os.path.join(c.d, "stage_events.py"))
        subprocess.run(["patch", "-s", "-p1", f], cwd=c.d, stdin=open(PATCH), check=True)
        for n in ("ledger_guard", "stage_events"): sys.modules.pop(n, None)
        open(os.path.join(c.d, "stage_events_store.py"), "w").write("class LazyAppender:\n    pass\n")      # a stand-in of engine/bifrost/stage_events_store.py: only the name the guard builds
        sys.path.insert(0, c.d); c.m = importlib.import_module("ledger_guard"); c.at_import = c.m.STAGE_EVENT_STORE
    @classmethod
    def tearDownClass(c):
        sys.path.remove(c.d); [sys.modules.pop(n, None) for n in ("ledger_guard", "stage_events")]; shutil.rmtree(c.d, ignore_errors=True)
    def setUp(self):
        self.log = os.path.join(self.d_log(), "ledger-fixes.log"); self.m.LOG = self.log; self.m.STAGE_EVENT_STORE = None; self.addCleanup(setattr, self.m, "STAGE_EVENT_STORE", None)
    def d_log(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); return d
    def w(self, b, key, new, **kw): return asyncio.run(self.m.write(b, key, new, by="writer-x", cmd="t", mode=kw.pop("mode", "update"), last=kw.pop("last", 10), **kw))
    def flagged(self): return [l for l in open(self.log)] if os.path.exists(self.log) else []

    def test_one_move_one_event_with_the_new_revision(self):
        s, b = Stream(), KV({"1233": {"stage": 2}}); self.m.STAGE_EVENT_STORE = s
        rev = self.w(b, "1233", {"stage": 3, "pr": 7})
        self.assertEqual(len(s.msgs), 1); subj, ev = s.msgs[0]
        self.assertEqual((subj, ev["ticket"], ev["from"], ev["to"], ev["source_rev"], ev["actor"], ev["pr"]), ("ENGINE_EVENTS.stage.1233", "1233", 2, 3, rev, "writer-x", 7))
        self.assertEqual(self.flagged(), [])

    def run_py(self, code):
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\n%s" % (self.d, code)], capture_output=True, text=True, cwd=self.d)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_the_store_is_wired_on_the_tower_and_off_under_unittest_and_pytest(self):
        self.assertIsNone(self.at_import)                                    # imported here, under unittest: off
        self.assertEqual(self.run_py("import ledger_guard; print(type(ledger_guard.STAGE_EVENT_STORE).__name__)"), "LazyAppender")
        self.assertEqual(self.run_py("sys.modules['pytest'] = object()\nimport ledger_guard; print(ledger_guard.STAGE_EVENT_STORE)"), "None")
        self.assertEqual(self.run_py("import unittest, ledger_guard; print(ledger_guard.STAGE_EVENT_STORE)"), "None")

    def test_a_missing_or_broken_store_module_leaves_it_off_and_the_import_works(self):
        os.rename(os.path.join(self.d, "stage_events_store.py"), os.path.join(self.d, "stage_events_store.py.off"))
        self.addCleanup(os.rename, os.path.join(self.d, "stage_events_store.py.off"), os.path.join(self.d, "stage_events_store.py"))
        self.assertEqual(self.run_py("import ledger_guard; print(ledger_guard.STAGE_EVENT_STORE)"), "None")

    def test_no_store_publishes_nothing_and_the_write_is_unchanged(self):
        b = KV({"1233": {"stage": 2}}); self.assertEqual(self.w(b, "1233", {"stage": 3}), 11)

    def test_a_write_that_keeps_the_stage_and_a_non_ticket_key_give_no_event(self):
        s = Stream(); self.m.STAGE_EVENT_STORE = s; b = KV({"1233": {"stage": 2}, "_keeper_prs": {"x": 1}})
        self.w(b, "1233", {"stage": 2, "owner": "q"}); self.w(b, "_keeper_prs", {"stage": 9}, mode="put")
        self.assertEqual(s.msgs, [])

    def test_a_new_row_is_an_event_from_none_and_the_old_given_by_the_caller_is_used(self):
        s = Stream(); self.m.STAGE_EVENT_STORE = s; b = KV()
        self.w(b, "7", {"stage": 0}, mode="create"); self.w(b, "7", {"stage": 1}, old={"stage": 0})
        self.assertEqual([(e["from"], e["to"]) for _, e in s.msgs], [(None, 0), (0, 1)])

    def test_a_failed_publish_never_fails_the_write_and_leaves_one_flagged_line_that_logged_does_not_count(self):
        self.m.STAGE_EVENT_STORE = Stream(fail=True); b = KV({"1233": {"stage": 2}})
        rev = self.w(b, "1233", {"stage": 3}); self.assertEqual(rev, 11)
        fl = self.flagged(); self.assertEqual(len(fl), 1); self.assertIn("FLAGGED stage event", fl[0]); self.assertIn("row 1233", fl[0])
        self.assertEqual(self.m.logged(paths=(self.log,)), set())          # the audit still sees revision 11 as not logged

    def test_a_row_that_cannot_be_read_before_the_write_is_flagged_not_guessed(self):
        s = Stream(); self.m.STAGE_EVENT_STORE = s; b = KV({"1233": {"stage": 2}}, fail_get=True)
        self.assertEqual(self.w(b, "1233", {"stage": 3}), 11)
        self.assertEqual(s.msgs, []); self.assertIn("could not be read", "".join(self.flagged()))

    def test_the_same_revision_published_twice_is_one_event(self):
        s = Stream(); ev = {"ticket": "1", "from": 1, "to": 2, "ts": 5, "actor": "a", "role": None, "basis": "b", "pr": None, "source_rev": 11}
        import stage_events
        r = [asyncio.run(stage_events.arecord(s, ev)) for _ in range(2)]
        self.assertEqual((r, len(s.msgs)), (["written", "duplicate"], 1))


if __name__ == "__main__": unittest.main()
