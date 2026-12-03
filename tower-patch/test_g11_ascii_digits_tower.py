"""Row 2077 (G11): the tower patches accept ASCII digits only (no fullwidth, Arabic-Indic or superscript digits as a row, PR number, time or KV key).
One class per patch file (AP1 to AP6). Each class runs the patched code where its base is in this repo (fixtures/ or tower-ref/), and has one always-run check
that the added lines of the patch carry no bare backslash-d and no bare isdigit. Nothing is written outside a temp directory; no NATS, no GitHub, no tower file.
Run alone: cd tower-patch && python3 -m unittest test_g11_ascii_digits_tower"""
import ast, asyncio, datetime, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); FX = os.path.join(HERE, "fixtures"); sys.path.insert(0, HERE)
import ledger_pr_read as R
import test_ledger_pr_read as P
FW = "\uff11\uff12\uff13"      # fullwidth 123
AR = "\u0663"                  # Arabic-Indic 3
SUP = "\u00b2"                 # superscript 2
HAVE_PATCH = shutil.which("patch") is not None
BARE = re.compile(r"\\d|\.isdigit\(\)|\.isnumeric\(\)|\.isdecimal\(\)")
def added(name):
    return [l[1:] for l in open(os.path.join(HERE, name)).read().splitlines() if l.startswith("+") and not l.startswith("+++")]
def bare(lines): return [l.strip()[:120] for l in lines if BARE.search(re.sub(r"(\S+?)\.isascii\(\) and \1\.isdigit\(\)", "", l))]
def patched_copy(base, patch, name, extra=()):
    d = tempfile.mkdtemp(); f = os.path.join(d, name); shutil.copy(base, f)
    for p in patch: subprocess.run(["patch", "-p1", "-s"], cwd=d, stdin=open(os.path.join(HERE, p)), check=True)
    for x in extra: shutil.copy(x, d)
    return d, f
def load(modname, f):
    sp = importlib.util.spec_from_file_location(modname, f); m = importlib.util.module_from_spec(sp); sys.modules[modname] = m; sp.loader.exec_module(m); return m
@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Ap1NewerMerged(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d, f = patched_copy(os.path.join(FX, "ledger_guard.live-01-12-41a07ef8.py"), ["ledger_guard_newer_merged.patch"], "ledger_guard.py"); c.m = load("lg_g11_ap1", f)
    @classmethod
    def tearDownClass(c): sys.modules.pop("lg_g11_ap1", None); shutil.rmtree(c.d, ignore_errors=True)
    def test_ap1_newer_merged_refuses_non_ascii_digits(self):
        m = self.m
        self.assertEqual(m.newer_rows({"title": "", "body": "rows: " + FW}), set())
        self.assertEqual(m.newer_rows({"title": "Row " + FW + ": x", "body": ""}), set())
        self.assertEqual(m.newer_rows({"title": "", "body": "rows: 123"}), {123})
        self.assertEqual(m.newer_rows({"title": "Row 7: x", "body": ""}), {7})   # the title list adds row 7 whatever the body gives
        g = dict(merged_at="2026-11-20T10:00:00Z")
        with mock.patch.object(R, "_call", return_value=(1, None, "no read")):
            self.assertEqual(m.newer_merged_pr(5, SUP, g, {}, "x")[0], None)
            r = m.newer_merged_pr(5, SUP, g, {}, "x"); self.assertEqual(r[0], None); self.assertIn("is not a number", r[1])
            r = m.newer_merged_pr(5, "7", g, {}, "x"); self.assertNotIn("is not a number", r[1])
            r = m.newer_merged_pr(5, "7", dict(merged_at="\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0660T\u0661\u0660:\u0660\u0660:\u0660\u0660Z"), {}, "x"); self.assertEqual(r[0], None); self.assertIn("is not known", r[1])
            r = m.newer_merged_pr(5, "7", g, {}, "x"); self.assertNotIn("is not known", r[1])
        self.assertTrue(m.NEWER_ISO.fullmatch("2026-11-20T10:00:00Z")); self.assertIsNone(m.NEWER_ISO.fullmatch("\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0660T\u0661\u0660:\u0660\u0660:\u0660\u0660Z"))
    def test_ap1_newer_rows_mixed_digit_bodies_and_titles_keep_only_the_ascii_row(self):
        m = self.m
        self.assertEqual(m.newer_rows({"title": "", "body": "rows: 5, " + AR}), {5})
        self.assertEqual(m.newer_rows({"title": "Row 7: x", "body": "rows: " + AR}), {7})   # the title list adds row 7 whatever the body gives
        self.assertEqual(m.newer_rows({"title": "Rows 5, " + AR + ": x", "body": ""}), {5})
        self.assertEqual(m.newer_rows({"title": "Rows 5 and " + FW + ": x", "body": ""}), {5})
        self.assertEqual(m.newer_rows({"title": "Row 5" + AR + ": x", "body": ""}), {5})   # one number, ASCII then Arabic-Indic: never int("5" + AR)
        self.assertEqual(m.newer_rows({"title": "Rows 5, 3" + AR + ": x", "body": ""}), {5, 3})
        self.assertEqual(m.newer_rows({"title": "", "body": "rows: 5" + AR}), {5})
    def test_ap1_pr_read_refuses_a_non_ascii_merged_at(self):
        arabic = "\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0660T\u0661\u0660:\u0660\u0660:\u0660\u0660Z"
        for at, ok in (("2026-11-20T10:00:00Z", True), (arabic, False)):
            d = P.FakeDume({(P.BF, 682): dict(title="Row 1765: x", body="y" * 800, merged_at=at)})
            if ok: self.assertEqual(R.read_pr(P.BF, 682, "wanda", d)["merged_at"], at)
            else:
                with self.assertRaises(R.NotRead) as e: R.read_pr(P.BF, 682, "wanda", d)
                self.assertIn("unknown shape", str(e.exception))
    def test_ap1_added_lines_have_no_bare_digit_class(self):
        self.assertEqual(bare(added("ledger_guard_newer_merged.patch")), [])
        self.assertEqual(bare([l for l in open(os.path.join(HERE, "ledger_pr_read.py")).read().splitlines() if "fullmatch" in l and "merged" in l]), [])
@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Ap2WoReads(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d, f = patched_copy(os.path.join(FX, "ledger_guard.live-03-12-3c76e6df.py"), ["ledger_guard_wo_reads.patch"], "ledger_guard.py"); c.m = load("lg_g11_ap2", f)
    @classmethod
    def tearDownClass(c): sys.modules.pop("lg_g11_ap2", None); shutil.rmtree(c.d, ignore_errors=True)
    def test_ap2_wo_reads_refuses_non_ascii_digits(self):
        m = self.m
        self.assertEqual(m.CHG.search("READ " + AR + " abcdef01 CHANGES").group(1), AR); self.assertIsNone(m.CHG.search("READ " + SUP + " abcdef01 CHANGES")); self.assertIsNone(m.WORX.match("READ " + AR + " abcdef01 CHANGES")); self.assertIsNone(m.WORX.match("READ " + AR + " abcdef01 APPROVE"))
        self.assertIsNone(m.WO_TOKEN.match("\uff11\uff12:\uff13\uff10")); self.assertIsNone(m.WO_TOKEN.match("12:" + "\uff13\uff10"))
        self.assertEqual(m.CHG.search("READ 3 abcdef01 CHANGES").group(1), "3"); self.assertEqual(m.WORX.match("READ 3 abcdef01 APPROVE").group(2), "3"); self.assertTrue(m.WO_TOKEN.match("12:30"))
    def reads(self, pr, who, text):
        log = os.path.join(self.d, "replies.jsonl")
        with open(log, "w", encoding="utf-8") as f: f.write(json.dumps({"ts": 5, "from": who, "text": text}, ensure_ascii=False) + "\n")
        return self.m.wo_reads(pr, log)
    def test_ap2_changes_with_non_ascii_digits_still_blocks_that_pr(self):
        """ruling WO-M44147: a CHANGES with any Unicode decimal digits folds to the integer (as origin/main did), so it blocks; fail closed"""
        for t in ("READ \u0667 aaaaaaaa CHANGES x", "READ #\u0660\u0667 aaaaaaaa CHANGES", "READ \uff17 aaaaaaaa CHANGES x", "READ #\uff10\uff17 aaaaaaaa CHANGES", "READ \u0667 aaaaaaaa REQUEST CHANGES"):
            with self.subTest(t=t): self.assertEqual([r[2] for r in self.reads(7, "hawkeye", t)], ["CHANGES"])
        self.assertEqual(self.reads(8, "hawkeye", "READ \u0667 aaaaaaaa CHANGES x"), [])   # another number: not blocked
    def test_ap2_superscript_and_other_non_decimal_digits_never_crash(self):
        for t in ("READ " + SUP + " aaaaaaaa CHANGES", "READ 7" + SUP + " aaaaaaaa CHANGES", "READ \u2467 aaaaaaaa CHANGES", "READ \u00bd aaaaaaaa CHANGES"):
            with self.subTest(t=t): self.assertEqual(self.reads(7, "hawkeye", t), [])
        self.assertEqual([r[2] for r in self.reads(7, "hawkeye", "READ " + SUP + " aaaaaaaa CHANGES\nREAD 7 aaaaaaaa CHANGES")], ["CHANGES"])   # an odd line does not hide a later real one
    def test_ap2_approve_with_non_ascii_digits_never_counts(self):
        for t in ("READ \u0667 aaaaaaaa APPROVE", "READ \uff17 aaaaaaaa APPROVE", "READ \u0660\u0667 aaaaaaaa APPROVE ok"):
            with self.subTest(t=t): self.assertEqual(self.reads(7, "hawkeye", t), [])
        self.assertEqual([r[2] for r in self.reads(7, "hawkeye", "READ 7 aaaaaaaa APPROVE ok")], ["APPROVE"])
    def test_ap2_worx_does_not_fold_non_ascii_digits_when_the_asked_pr_is_that_string(self):
        """reader Low: with pr 7 a folded digit never equals "7", so only a caller passing the same non-ASCII string can see a WORX fold; the line must not count, the ASCII form must"""
        for dig, ascii_ in ((AR, "3"), ("\u0667", "7"), (FW, "123"), ("\uff17", "7")):
            for pre in ("", "parker ", "12:30 parker: "):
                with self.subTest(dig=dig, pre=pre):
                    self.assertEqual(self.reads(dig, "parker", pre + "READ " + dig + " aaaaaaaa APPROVE ok"), [])
                    self.assertEqual(self.reads(dig, "parker", pre + "READ " + dig + " aaaaaaaa CHANGES"), [])   # WORX alone: CHG is the one fold and needs int(), see the CHANGES test above
                    self.assertEqual([r[2] for r in self.reads(ascii_, "parker", pre + "READ " + ascii_ + " aaaaaaaa APPROVE ok")], ["APPROVE"])
    def test_ap2_added_lines_have_no_bare_digit_class(self):
        """CHG is the one deliberate fold: its PR number is a Unicode decimal group (the single bare backslash-d), every other pattern stays ASCII-only"""
        ls = added("ledger_guard_wo_reads.patch"); chg = [l for l in ls if l.startswith("CHG = ")]
        self.assertEqual(len(chg), 1); self.assertEqual(chg[0].count("\\d"), 1); self.assertIn(r"#?\s*(\d{1,18})\s+", chg[0]); self.assertEqual(bare([chg[0].replace(r"(\d{1,18})", "(N)")]), [])
        self.assertEqual(bare([l for l in ls if l.startswith(("WORX = ", "WO_TOKEN = "))]), [])
class Ap3KnownLead(unittest.TestCase):
    """the two patterns are read out of the added lines of the patch and run as they are (the live ~/wo files are not kept in this repo)"""
    @staticmethod
    def pat(marker):
        ls = [l for l in added("hawkeye_known_lead.patch") if marker in l]; assert len(ls) == 1, ls
        return re.search(r're\.match\(r"((?:[^"\\]|\\.)*)"', ls[0]).group(1)
    def test_ap3_known_lead_refuses_non_ascii_digits(self):
        b = re.compile(self.pat("team-(?:cap|banner|stark|hawkeye)-")); o = re.compile(self.pat("(Romanoff|Wanda|Jarvis|Cap|Banner|Stark|Friday|Hawkeye)"))
        self.assertIsNone(b.match("team-cap-" + FW + "-x")); self.assertEqual(b.match("team-hawkeye-7-" + FW + "-x").group(1), "7")
        self.assertEqual(b.match("team-cap-123-x").group(1), "123"); self.assertEqual(b.match("team-hawkeye-7-2").group(1), "7-2")
        self.assertIsNone(o.match("Wanda " + AR)); self.assertEqual(o.match("Wanda 3").group(1), "Wanda"); self.assertEqual(o.match("Wanda: x").group(1), "Wanda")
    def test_ap3_added_lines_have_no_bare_digit_class(self): self.assertEqual(bare(added("hawkeye_known_lead.patch")), [])
@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Ap4Rework(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d, f = patched_copy(os.path.join(REF, "ledger.py"), [], "ledger.py"); subprocess.run(["patch", "-s", f, os.path.join(HERE, "ledger_rework.patch")], check=True)
        sys.path.insert(0, REF); sys.path.insert(0, c.d); c.m = load("ledger", f)
    @classmethod
    def tearDownClass(c): sys.path.remove(REF); sys.path.remove(c.d); sys.modules.pop("ledger", None); shutil.rmtree(c.d, ignore_errors=True)
    def run_cmd(self, kv, args):
        out = []
        try: asyncio.run(self.m.rework_run(kv, args, 100, dc_dir=self.d, log_path=os.path.join(self.d, "fixes.log"), out=out.append)); return "ok", out
        except SystemExit as e: return str(e.code), out
    def test_ap4_rework_refuses_non_ascii_digits(self):
        class KV:
            def __init__(s): s.writes = []
            async def get(s, k): raise KeyError(k)
            async def update(s, k, data, last=None): s.writes.append(k)
        for row in (SUP, AR, FW):
            kv = KV(); msg, _ = self.run_cmd(kv, [row, "--reason", "r", "--apply"])
            self.assertTrue(msg.startswith("usage: ledger.py rework"), (row, msg)); self.assertEqual(kv.writes, [])
        kv = KV(); msg, _ = self.run_cmd(kv, ["2", "--reason", "r", "--apply"]); self.assertFalse(msg.startswith("usage:"), msg); self.assertEqual(kv.writes, [])
    def test_ap4_added_lines_have_no_bare_digit_class(self): self.assertEqual(bare(added("ledger_rework.patch")), [])
class Val:
    def __init__(self, v, r): self.value, self.revision = v, r
class KV5:
    def __init__(self, rows): self.d, self.rev = {k: json.dumps(v).encode() for k, v in rows.items()}, 10
    async def get(self, k): return Val(self.d[k], self.rev)
    async def _w(self, k, v): self.rev += 1; self.d[k] = v; return self.rev
    async def update(self, k, v, last=None): return await self._w(k, v)
    async def create(self, k, v): return await self._w(k, v)
    async def put(self, k, v): return await self._w(k, v)
class Stream:
    def __init__(self): self.msgs, self.ids = [], set()
    async def append(self, subject, payload, msg_id):
        if msg_id in self.ids: return False
        self.ids.add(msg_id); self.msgs.append((subject, json.loads(payload))); return True
@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Ap5StageEvents(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d, f = patched_copy(os.path.join(FX, "ledger_guard.live-01-12.py"), ["ledger_guard_stage_events.patch"], "ledger_guard.py", [os.path.join(HERE, "..", "engine", "bifrost", "stage_events.py")])
        open(os.path.join(c.d, "stage_events_store.py"), "w").write("class LazyAppender:\n    pass\n")
        for n in ("ledger_guard", "stage_events"): sys.modules.pop(n, None)
        sys.path.insert(0, c.d); c.m = importlib.import_module("ledger_guard"); c.m.LOG = os.path.join(c.d, "ledger-fixes.log")
    @classmethod
    def tearDownClass(c): sys.path.remove(c.d); [sys.modules.pop(n, None) for n in ("ledger_guard", "stage_events")]; shutil.rmtree(c.d, ignore_errors=True)
    def w(self, b, key, new, **kw): return asyncio.run(self.m.write(b, key, new, by="writer-x", cmd="t", mode="update", last=10, **kw))
    def test_ap5_stage_events_refuses_non_ascii_keys(self):
        for key in (SUP, AR, FW):
            s = Stream(); self.m.STAGE_EVENT_STORE = s; self.addCleanup(setattr, self.m, "STAGE_EVENT_STORE", None)
            self.w(KV5({key: {"stage": 2}}), key, {"stage": 3}); self.assertEqual(s.msgs, [], key)
        s = Stream(); self.m.STAGE_EVENT_STORE = s; self.w(KV5({"5": {"stage": 2}}), "5", {"stage": 3}); self.assertEqual(len(s.msgs), 1)
    def test_ap5_added_lines_have_no_bare_digit_class(self): self.assertEqual(bare(added("ledger_guard_stage_events.patch")), [])
@unittest.skipUnless(HAVE_PATCH, "the `patch` binary is not installed")
class Ap6FeedKv(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.d = tempfile.mkdtemp()
        f = os.path.join(c.d, "bifrost_feed.py"); shutil.copy(os.path.join(REF, "bifrost_feed.py"), f); subprocess.run(["patch", "-s", f, os.path.join(HERE, "bifrost_feed_kv.patch")], check=True)
        src = open(f).read(); keep = []
        for n in ast.parse(src).body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and (n.name.startswith("_kv") or n.name in ("fetch_rows", "rows_from", "moves_from", "source_label")): keep.append(n)
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("KV_MAP", "KV_PROV", "B2_STAGES"): keep.append(n)
        c.ns = dict(asyncio=asyncio, json=json, os=os, datetime=datetime, H="/nonexistent", NC="not checked", DUBAI=datetime.timezone(datetime.timedelta(hours=4))); exec(compile(ast.Module(keep, []), "k", "exec"), c.ns)
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.d, ignore_errors=True)
    def test_ap6_feed_kv_leaves_out_non_ascii_keys(self):
        class B:
            async def keys(s): return ["5", SUP, AR, FW, "_keeper_prs"]
        self.assertEqual(asyncio.run(self.ns["_kv_keys"](B())), ["5"])
        v = json.dumps(dict(stage=2, release="2.0", title="t", owner="o", pr=None, hold=None, src="x", by="b", ts=1000)).encode()
        rows = self.ns["rows_from"]({"5": v, SUP: v, AR: v}); self.assertEqual(list(rows), ["5"])
        self.ns["moves_from"](rows, {})
    def test_ap6_added_lines_have_no_bare_digit_class(self): self.assertEqual(bare(added("bifrost_feed_kv.patch")), [])
if __name__ == "__main__": unittest.main()
