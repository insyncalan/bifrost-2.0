"""bifrost_feed_stage_events.patch (row 1879 AP5, AP6, AP8, AP9, AP10) against the LIVE copy fixtures/../handover (sha below, from bifrost branch jarvis-live-feed-01-12, 01-12).
Two kinds of test: (1) the patch applies with plain `patch -p1`, compiles and reverses to the live bytes; (2) the PATCHED text of the two blocks it changes (the top block that reads the mode and the log, and the persist block) is run as it stands in the patched file, with real stage_events.py and a fake log, in a temp folder. LIMIT: the whole feed script is NOT run here (it needs ~/wo modules stage7, ledger_read, stage_hist, the gh data and a tower); the glue between the two blocks and the 2.0 recent_moves line (a 3-line text hunk) is NOT CHECKED beyond compiling."""
import textwrap, datetime, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, types, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); PATCH = os.path.join(HERE, "bifrost_feed_stage_events.patch"); LIVE = os.path.join(HERE, "fixtures", "bifrost_feed.live-01-12.py")
ENGINE = os.path.join(HERE, "..", "engine", "bifrost"); sys.path.insert(0, ENGINE)
import stage_events as se
LIVE_SHA = "3804a87a8ab5f704d0ae993a6e5393d895438e4262b17c0a9112f825f70dee6d"      # handover/bifrost_feed.live-01-12.py on bifrost branch jarvis-live-feed-01-12 (bf3d6bc3)
T0 = 1_800_000_000; DUBAI = datetime.timezone(datetime.timedelta(hours=4))
HAVE_PATCH = shutil.which("patch") is not None


def patched_text():
    d = tempfile.mkdtemp(); f = os.path.join(d, "bifrost_feed.py"); shutil.copy(LIVE, f)
    subprocess.run(["patch", "-s", "-p1", f], cwd=d, stdin=open(PATCH), check=True); t = open(f).read(); shutil.rmtree(d, True); return t


def between(t, a, b):
    i = t.index(a); return t[i:t.index(b, i)]


class Store:
    def __init__(self, events=(), fail=False): self.events, self.fail = list(events), fail
    def read_all(self):
        if self.fail: raise ConnectionError("down")
        return [("s", json.dumps(e).encode()) for e in self.events]


def ev(t, frm, to, rev, ts):
    return se.event_of(t, None if frm is None else {"stage": frm}, {"stage": to, "pr": 5}, rev, "w", None, ts)


def jl(p, d=None):
    try: return json.load(open(p))
    except Exception: return d


def jsave(p, o): open(p, "w").write(json.dumps(o))


@unittest.skipUnless(HAVE_PATCH and os.path.exists(LIVE), "needs the `patch` binary and the live fixture")
class Apply(unittest.TestCase):
    def test_fixture_is_the_live_copy(self): self.assertEqual(hashlib.sha256(open(LIVE, "rb").read()).hexdigest(), LIVE_SHA)

    def test_applies_plain_compiles_and_reverses_to_the_live_bytes(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "bifrost_feed.py"); shutil.copy(LIVE, f)
        r = subprocess.run(["patch", "-p1"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        for w in ("fuzz", "offset", "rej"): self.assertNotIn(w, out.lower())
        py_compile.compile(f, cfile=os.path.join(d, "x.pyc"), doraise=True)
        r = subprocess.run(["patch", "-R", "-p1"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(hashlib.sha256(open(f, "rb").read()).hexdigest(), LIVE_SHA)


@unittest.skipUnless(HAVE_PATCH and os.path.exists(LIVE), "needs the `patch` binary and the live fixture")
class Blocks(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        t = patched_text()
        c.top = between(t, "try: import stage_events, stage_events_store", "moves = []; items = []"); c.derive = t
        c.persist = between(t, "# ---------- persist state", "# ---------- board Release per row")
        c.mv = between(t, "    if SE_MODE == \"log\":      # row 1879: the moves come", "    # release dropdown")

    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True); self.ST, self.OUT = self.d + "/st", self.d + "/out"
        os.makedirs(self.ST + "/snapshots"); os.makedirs(self.OUT)

    def top_run(self, mode_text, store, ready=True, **extra):
        if os.path.exists(self.ST + "/stage_events.mode"): os.remove(self.ST + "/stage_events.mode")
        if ready is not None: jsave(self.ST + "/stage_events_compare.json", {"cut_ready": ready, "cut_why": "2 difference(s) on 05-12-2026"})
        if mode_text is not None: open(self.ST + "/stage_events.mode", "w").write(mode_text)
        jsave(self.ST + "/prev.json", {"1": {"stage": 1, "since": 5, "since_src": "old"}})
        mod = types.ModuleType("stage_events_store"); mod.open_reader = lambda: store; sys.modules["stage_events_store"] = mod; self.addCleanup(sys.modules.pop, "stage_events_store", None)
        ns = dict(dict(jl=jl, ST=self.ST, os=os), **extra); exec(self.top, ns); return ns

    def persist_run(self, mode, events, items=None, moves=(), now=T0 + 100):
        items = items or [{"row": 1, "title": "T" * 100, "release": "2.0", "stage": 2, "since": T0, "since_src": "s"}]
        sh = types.SimpleNamespace(dt_full=lambda t: "DT")
        ns = dict(SE_MODE=mode, SE_EVENTS=events, items=items, moves=list(moves), ST=self.ST, OUT=self.OUT, jl=jl, jsave=jsave, json=json, os=os, datetime=datetime, NOW=now, DUBAI=DUBAI,
                  stage_hist=sh, hm=lambda t: "HM", stage_events=se); exec(self.persist, ns); return ns

    def test_mode_file_missing_unknown_and_the_log_is_not_read_in_file_mode(self):
        for text, want in (("file", "file"), (None, "dual"), ("junk", "dual"), ("log", "log")):
            ns = self.top_run(text, Store([ev("1", 1, 2, 7, T0)]), stage_events=se)
            self.assertEqual(ns["SE_MODE"], want, text)
        ns = self.top_run("file", Store(fail=True), stage_events=se); self.assertIsNone(ns["SE_EVENTS"])      # file mode never opens the log
        self.assertEqual(ns["prev"], {"1": {"stage": 1, "since": 5, "since_src": "old"}})

    def test_log_mode_makes_prev_from_the_log_and_no_baseline(self):
        ns = self.top_run("log", Store([ev("1", 1, 2, 7, T0)]), stage_events=se)
        self.assertEqual((ns["prev"]["1"]["stage"], ns["prev"]["1"]["since"], ns["baseline"], ns["SE_MODE"]), (2, T0, False, "log"))

    def test_log_mode_with_an_unreadable_log_uses_no_prev_json_and_invents_nothing(self):
        ns = self.top_run("log", Store(fail=True), stage_events=se)         # prev.json holds row 1 at stage 1 (top_run writes it): it must not be used
        self.assertEqual((ns["SE_EVENTS"], ns["prev"], ns["baseline"]), (None, {}, True))

    def test_log_mode_opens_no_state_file_at_all(self):
        opened = []

        def spy(path, d=None):
            opened.append(path); return jl(path, d)
        ns = self.top_run("log", Store([ev("1", 1, 2, 7, T0)]), stage_events=se, jl=spy)
        self.assertEqual([p for p in opened if p.endswith("prev.json")], [])
        ns = self.top_run("dual", Store([ev("1", 1, 2, 7, T0)]), stage_events=se, jl=spy)
        self.assertEqual(len([p for p in opened if p.endswith("prev.json")]), 1)      # the old paths still read it

    def test_log_mode_is_refused_until_cut_ready_and_the_feed_says_why(self):
        for ready in (False, None):
            ns = self.top_run("log", Store([ev("1", 1, 2, 7, T0)]), ready=ready, stage_events=se)
            self.assertEqual(ns["SE_MODE"], "dual")
            self.assertIn("log mode refused", ns["SE_GATE"])
            self.assertEqual(ns["prev"]["1"]["since"], 5)                       # dual: prev.json is read as before
        ns = self.top_run("log", Store([ev("1", 1, 2, 7, T0)]), stage_events=se)
        self.assertEqual((ns["SE_MODE"], ns["SE_GATE"]), ("log", None))
        ns = self.top_run("dual", Store([]), ready=False, stage_events=se)
        self.assertEqual((ns["SE_MODE"], ns["SE_GATE"]), ("dual", None))

    def test_a_row_with_no_event_in_the_log_is_no_first_sighting(self):
        t = patched_text()
        line = textwrap.dedent(between(t, '    if pv and pv["stage"] == stage:', "    age = round"))
        def run(mode, pv, baseline=False):
            ns = dict(SE_MODE=mode, pv=pv, stage=3, since=1000, since_src="ledger row time (approximate)", NOW=T0, baseline=baseline, moves=[], mv={"t": 1}, stage_hist=types.SimpleNamespace(dt_full=lambda x: "DT"))
            exec(line.replace("    ", "", 0), ns)
            return ns
        ns = run("log", None)
        self.assertEqual((ns["since"], ns["moves"]), (1000, []))
        self.assertTrue(ns["since_src"].startswith("no event in the log (ledger row time"))
        ns = run("dual", None)                                                    # the old path is unchanged
        self.assertEqual((ns["since"], len(ns["moves"]), ns["since_src"].startswith("first seen")), (T0, 1, True))
        ns = run("log", {"stage": 3, "since": 77, "since_src": "moved x (event log)"})
        self.assertEqual((ns["since"], ns["moves"]), (77, []))

    def test_feed_with_no_state_files_is_the_same(self):
        evs = [ev("1", 1, 2, 7, T0), ev("2", 0, 1, 3, T0 + 9)]
        a = self.persist_run("log", evs); out_a = open(self.OUT + "/movements.jsonl").read()
        self.assertEqual(os.listdir(self.ST + "/snapshots"), []); self.assertFalse(os.path.exists(self.ST + "/movements.jsonl")); self.assertFalse(os.path.exists(self.ST + "/prev.json"))
        shutil.rmtree(self.ST); shutil.rmtree(self.OUT); os.makedirs(self.ST + "/snapshots"); os.makedirs(self.OUT)      # the three old files are not there: the same output
        b = self.persist_run("log", evs)
        self.assertEqual((open(self.OUT + "/movements.jsonl").read(), b["hist"]), (out_a, a["hist"]))

    def test_out_copy_keeps_its_shape_and_title_and_release_come_from_the_items(self):
        self.persist_run("log", [ev("1", 1, 2, 7, T0)])
        m = json.loads(open(self.OUT + "/movements.jsonl").read().splitlines()[0])
        self.assertEqual(sorted(m), sorted(se.MOVE_KEYS)); self.assertEqual((m["row"], m["title"], m["release"], m["from"], m["to"], m["dt"], m["hm"]), (1, "T" * 90, "2.0", 1, 2, "DT", "HM"))

    def test_unreadable_log_is_not_checked_and_the_last_good_out_copy_stays(self):
        open(self.OUT + "/movements.jsonl", "w").write("LAST GOOD\n")
        ns = self.persist_run("log", None)
        self.assertEqual((open(self.OUT + "/movements.jsonl").read(), ns["hist"]), ("LAST GOOD\n", []))

    def test_dual_mode_writes_the_old_files_and_one_compare_result_a_day(self):
        open(self.ST + "/movements.jsonl", "w").write(json.dumps({"t": T0 + 5, "row": 1, "to": 2, "from": 1}) + "\n")
        jsave(self.ST + "/stage_events_compare.json", {"start": T0 - 10, "daily": {"30-11-2026": 0}})
        evs = [ev("1", 1, 2, 7, T0), ev("9", 3, 4, 8, T0)]                                  # the feed saw row 1 five seconds later; row 9 is 100 s old: pending
        self.persist_run("dual", evs)
        c = json.load(open(self.ST + "/stage_events_compare.json"))
        self.assertEqual((c["matched"], c["diffs"], c["start"], c["pending"]), (1, 0, T0 - 10, [["9", 4, T0]]))
        self.assertTrue(os.path.exists(self.ST + "/prev.json")); self.assertEqual(len(c["daily"]), 2); self.assertEqual(c["daily"]["30-11-2026"], 0)
        self.persist_run("dual", evs, now=T0 + 5000)                                         # 20 minutes passed, still no feed move for row 9: a difference
        c = json.load(open(self.ST + "/stage_events_compare.json"))
        self.assertEqual((c["diffs"], c["only_log"], len(c["daily"]), c["pending"]), (1, [["9", 4, T0]], 2, []))      # the same day is replaced, not added

    def test_log_mode_gives_the_board_display_stages_and_drops_a_move_inside_one_display_stage(self):
        KV_MAP = {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}      # the live map (feed line 319)
        evs = [ev("1", None, 0, 1, T0), ev("1", 0, 3, 2, T0 + 1), ev("1", 3, 4, 3, T0 + 2), ev("1", 4, 6, 4, T0 + 3), ev("2", 1, 99, 5, T0 + 4)]
        ns = dict(SE_MODE="log", SE_LOG_MOVES=[se.movement_of(e) for e in evs], _mv=["kv history"], feed={}, KV_MAP=KV_MAP, stage_events=se)
        exec(textwrap.dedent(self.mv), ns)
        self.assertEqual([(m["from"], m["to"]) for m in ns["_mv"]], [(None, 0), (0, 3), (3, 4)])      # KV 3 to 4 is no move; an unknown stage is left out
        ns = dict(SE_MODE="log", SE_LOG_MOVES=None, _mv=["kv history"], feed={}, KV_MAP=KV_MAP, stage_events=se)
        exec(textwrap.dedent(self.mv), ns)
        self.assertEqual((ns["_mv"], ns["feed"]), (["kv history"], {}))        # unreadable: the KV-history moves stay; the words are added LAST, see test_the_not_checked_words_come_after_the_2_0_block_replaces_the_list
        ns = dict(SE_MODE="dual", SE_LOG_MOVES=[], _mv=["kv history"], feed={}, KV_MAP=KV_MAP, stage_events=se)
        exec(textwrap.dedent(self.mv), ns)
        self.assertEqual((ns["_mv"], ns["feed"]), (["kv history"], {}))                           # dual mode does not touch the 2.0 moves

    def test_the_not_checked_words_come_after_the_2_0_block_replaces_the_list(self):
        t = patched_text()
        replace_at = t.index('feed["baseline"] = False; feed["not_checked"] = [')       # the live 2.0 block REPLACES the list here
        last = t.index('if SE_MODE == "log" and SE_LOG_MOVES is None and stage_events.NC not in feed.get("not_checked", [])')
        save_at = t.index('jsave(OUT + "/feed.json", feed)')
        self.assertTrue(replace_at < last < save_at)
        self.assertEqual(t.count("stage_events.NC"), 2)      # the one condition and the one append, nowhere before the replace
        self.assertTrue(all(i > replace_at for i in [m for m in range(len(t)) if t.startswith("stage_events.NC", m)]))
        line = textwrap.dedent(between(t, 'if SE_GATE and SE_GATE not in feed.get("not_checked", [])', "if stage_events: stage_events.cut_mark"))
        for feed, mode, moves, want in (({"not_checked": ["other"]}, "log", None, ["other", "stage moves not checked"]),
                                        ({"not_checked": ["other", "stage moves not checked"]}, "log", None, ["other", "stage moves not checked"]),
                                        ({}, "log", None, ["stage moves not checked"]),
                                        ({"not_checked": ["other"]}, "log", [], ["other"]),
                                        ({"not_checked": ["other"]}, "dual", None, ["other"]),
                                        ({"not_checked": ["other"]}, "file", None, ["other"])):
            ns = dict(feed=dict(feed), SE_MODE=mode, SE_LOG_MOVES=moves, SE_GATE=None, stage_events=se)
            exec(line, ns)
            self.assertEqual(ns["feed"].get("not_checked", []), want, (feed, mode, moves))

    def test_the_cut_time_is_marked_by_the_last_step_of_the_feed_after_the_mode_is_known(self):
        t = patched_text()
        mark = t.index("stage_events.cut_mark(ST, SE_MODE, NOW)")
        self.assertTrue(t.index("SE_MODE, SE_GATE = stage_events.mode_gate") < mark < t.index('jsave(OUT + "/feed.json", feed)'))
        self.assertEqual(t.count("cut_mark"), 1)
        line = textwrap.dedent(between(t, "if stage_events: stage_events.cut_mark", 'jsave(OUT + "/feed.json", feed)'))
        for mode, marked in (("log", True), ("dual", False), ("file", False)):
            shutil.rmtree(self.ST, True); os.makedirs(self.ST)
            exec(line, dict(stage_events=se, ST=self.ST, SE_MODE=mode, NOW=T0 + 7.5))
            self.assertEqual(os.path.exists(self.ST + "/stage_events_cut.json"), marked, mode)
        exec(line, dict(stage_events=se, ST=self.ST, SE_MODE="dual", NOW=T0 + 9))      # the flag went back: the cut file goes
        self.assertFalse(os.path.exists(self.ST + "/stage_events_cut.json"))
        exec(line, dict(stage_events=None, ST=self.ST, SE_MODE="log", NOW=T0))         # no module: nothing happens, nothing raises

    def test_flag_back_to_file_restores_the_old_path_and_touches_no_log(self):
        self.persist_run("file", None, moves=[{"t": 1, "row": 1, "to": 2, "from": 1}])
        self.assertEqual(len(open(self.ST + "/movements.jsonl").read().splitlines()), 1)
        self.assertTrue(os.path.exists(self.ST + "/prev.json")); self.assertFalse(os.path.exists(self.ST + "/stage_events_compare.json"))
        self.assertEqual(len(open(self.OUT + "/movements.jsonl").read().splitlines()), 1)


if __name__ == "__main__": unittest.main()
