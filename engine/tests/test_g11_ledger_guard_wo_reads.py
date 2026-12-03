"""Row 1938 AP1-AP6: the tower stage 7 gate and the READ lines of work-order messages (wo_reads, WORX, stage7_check).
Base = tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py (the live tower file of 03-12, sha256 3c76e6df..., read_record_and_numbering and stage_events already in it, wo_reads_1893 NOT in it), NO patch applied before the new one. AP1-AP5 run on that bare file without the new patch (red); AP6 needs tower-patch/ledger_guard_wo_reads.patch (patch -p1 on the fixture).
Temp folder, made-up message log, the real wo_reads and stage7_check: no NATS, no GitHub, nothing written to the tower."""
import hashlib, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
from tests import derived_pins as dp  # noqa: E402
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TP = os.path.join(ROOT, "tower-patch"); FIX = os.path.join(TP, "fixtures", "ledger_guard.live-03-12-3c76e6df.py")
FIX_SHA = dp.frozen_sha("tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py")
NEW = os.path.join(TP, "ledger_guard_wo_reads.patch")
HEAD = "a" * 40; H8 = "a" * 8
READERS = ("cap", "banner", "stark", "parker", "hawkeye", "lang", "romanoff")
def row(owner="Owner-x", author="Author-y"):
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 1]]})
    if author: g["pr_author"] = author
    return dict(row=1, stage=6, pr=7, owner=owner, gh_state=g)
def build(tmp, new=False):
    assert hashlib.sha256(open(FIX, "rb").read()).hexdigest() == FIX_SHA, "fixture changed"
    f = os.path.join(tmp, "ledger_guard.py"); shutil.copy(FIX, f)
    for p in ([NEW] if new else []): subprocess.run(["patch", "-p1", "-s"], cwd=tmp, stdin=open(p), check=True)
    return f
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = build(c.tmp, new=os.path.exists(NEW))
        sp = importlib.util.spec_from_file_location("ledger_guard_1938", c.f); c.m = importlib.util.module_from_spec(sp); sys.modules["ledger_guard_1938"] = c.m; sp.loader.exec_module(c.m)
        c.m.KEEPER_STATE = os.path.join(c.tmp, "keeper.json"); c.m.SENT_LOG = os.path.join(c.tmp, "replies.jsonl"); c.m.PR_COMMITS = os.path.join(c.tmp, "pc.json")
        json.dump({"reads": {"by_cid": {}}, "closed_prs": {}}, open(c.m.KEEPER_STATE, "w")); json.dump({}, open(c.m.PR_COMMITS, "w"))
    @classmethod
    def tearDownClass(c): sys.modules.pop("ledger_guard_1938", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def log(self, *lines):
        with open(self.m.SENT_LOG, "w") as f:
            for ts, who, text in lines: f.write(json.dumps({"ts": ts, "from": who, "text": text}) + "\n")
    def gate(self, *lines, **kw):
        self.log(*lines); return self.m.stage7_check(row(**kw), dict(stage=7), by="x", now=1_800_000_000)[1]
    def reads(self, who, text): self.log((5, who, text)); return self.m.wo_reads(7, self.m.SENT_LOG)
class Gate(Base):
    def test_a_changes_behind_a_long_prefix_blocks(self):
        pre = "x" * 52 + " "; self.assertEqual(len(pre), 53)
        miss = self.gate((100, "hawkeye", "READ 7 %s APPROVE ok" % H8), (101, "hawkeye", pre + "READ 7 %s CHANGES x" % H8))
        self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss)
    def test_only_a_listed_reader_approves(self):
        for who in READERS + tuple(r.upper() for r in READERS) + ("Hawkeye",):
            self.assertEqual(self.gate((5, who, "READ 7 %s APPROVE x" % H8)), [], who)
        miss = self.gate((5, "some-script", "READ 7 %s APPROVE x" % H8)); self.assertTrue(any("none recorded" in x for x in miss), miss)
    def test_owner_and_pr_author_never_approve(self):
        for who in ("cap", "stark"):
            miss = self.gate((5, who, "READ 7 %s APPROVE x" % H8), owner="cap", author="stark")
            self.assertIn("read on the final head %s of PR 7: none recorded" % H8, " | ".join(miss), who)
        self.assertEqual(self.gate((5, "hawkeye", "READ 7 %s APPROVE x" % H8), owner="cap", author="stark"), [])
        miss = self.gate((5, "cap", "READ 7 %s APPROVE x" % H8), owner="cap", author=None); self.assertIn("none recorded", " | ".join(miss))
        self.assertEqual(self.gate((5, "stark", "READ 7 %s APPROVE x" % H8), owner="cap", author=None), [], "no pr_author: only the owner is excluded")
    def test_any_changes_blocks(self):
        for who in ("some-script", "cap", "stark"):
            with self.subTest(sender=who):
                miss = self.gate((100, "hawkeye", "READ 7 %s APPROVE ok" % H8), (101, who, "READ 7 %s CHANGES x" % H8), owner="cap", author="stark")
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, who)
    def test_f1_a_first_line_changes_survives_a_read_on_a_later_line(self):
        R = "READ 7 %s " % H8
        for text in (R + "CHANGES x\n" + R + "APPROVE quoted", R + "APPROVE quoted\n" + R + "CHANGES x"):
            with self.subTest(text=text):
                miss = self.gate((100, "hawkeye", R + "APPROVE ok"), (101, "stark", text))
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, text)
    def test_f2_a_changes_from_a_falsy_or_missing_sender_blocks(self):
        for who in (None, "", 0, [], "ABSENT"):
            with self.subTest(sender=who):
                self.log((100, "hawkeye", "READ 7 %s APPROVE ok" % H8))
                rec = {"ts": 101, "text": "READ 7 %s CHANGES x" % H8}
                if who != "ABSENT": rec["from"] = who
                open(self.m.SENT_LOG, "a").write(json.dumps(rec) + "\n")
                miss = self.m.stage7_check(row(), dict(stage=7), by="x", now=1_800_000_000)[1]
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, repr(who))
    def test_f2_an_approve_from_an_empty_sender_is_still_dropped(self):
        self.assertEqual(self.reads("", "READ 7 %s APPROVE x" % H8), [])
class Lines(Base):
    def test_an_approve_counts_only_after_allowed_tokens(self):
        r = "READ 7 %s APPROVE" % H8
        for pre in ("", "jarvis 21:03 hawkeye: ", "WO-M12345 ", "UPDATE: ", "cap: 09:15 UPDATE: "):
            self.assertEqual(len(self.reads("hawkeye", pre + r)), 1, repr(pre))
        for pre in ("thanks for ", "cap hawkeye lang romanoff ", "cap: 09:15 UPDATE: WO-M1 ", "hello cap "):
            self.assertEqual(len(self.reads("hawkeye", pre + r)), 0, repr(pre))
    def test_f1_the_prefix_stays_on_the_same_line_as_the_read(self):
        R = "READ 7 %s " % H8
        self.assertEqual(self.reads("hawkeye", "cap\n" + R + "APPROVE"), [], "a prefix on line 1 must not vouch for a READ on line 2")
        self.assertEqual(len(self.reads("hawkeye", "cap " + R + "APPROVE")), 1)
    def test_f1_a_changes_on_any_line_is_kept(self):
        R = "READ 7 %s " % H8
        for text in (R + "CHANGES x\n" + R + "APPROVE quoted", "see below\n" + R + "CHANGES x", R + "APPROVE q\nthanks for " + R + "CHANGES x"):
            self.assertIn("CHANGES", [x[2] for x in self.reads("stark", text)], repr(text))
    def test_f3_an_approve_with_trailing_text_on_the_verdict_word_is_refused(self):
        R = "READ 7 %s " % H8
        for bad in ("APPROVE-NOT", "APPROVE? not sure", "APPROVEDX", "APPROVE!", "APPROVE/no"):
            self.assertEqual(self.reads("hawkeye", R + bad), [], bad)
        for ok in ("APPROVE", "APPROVE ok", "APPROVE: ok", "APPROVE. ok", "APPROVE, ok", "APPROVE; ok"):
            self.assertEqual(len(self.reads("hawkeye", R + ok)), 1, ok)
        self.assertIn("CHANGES", [x[2] for x in self.reads("stark", R + "CHANGES-NOT")], "a CHANGES with trailing text still blocks")
class Apply(unittest.TestCase):
    def test_the_patch_applies_and_reverses(self):
        self.assertTrue(os.path.exists(NEW), "tower-patch/ledger_guard_wo_reads.patch is missing")
        tmp = tempfile.mkdtemp()
        try:
            f = build(tmp); h0 = hashlib.sha256(open(f, "rb").read()).hexdigest()
            p = subprocess.run(["patch", "-p1"], cwd=tmp, stdin=open(NEW), capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertNotIn("fuzz", (p.stdout + p.stderr).lower()); self.assertNotIn("offset", (p.stdout + p.stderr).lower())
            subprocess.run([sys.executable, "-m", "py_compile", f], check=True)
            p = subprocess.run(["patch", "-p1", "-R"], cwd=tmp, stdin=open(NEW), capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(hashlib.sha256(open(f, "rb").read()).hexdigest(), h0)
        finally: shutil.rmtree(tmp, ignore_errors=True)
class BadTs(Base):
    """Row 1938 D1 and D2."""
    def test_d1_a_bad_ts_never_drops_the_other_reads(self):
        R = "READ 7 %s " % H8
        for bad in ("abc", "12:30", 1e999, float("nan"), [1], None, {}):
            with self.subTest(ts=repr(bad)):
                self.log((bad, "hawkeye", R + "APPROVE"), (1, "x", R + "CHANGES"))
                self.assertIn("CHANGES", [x[2] for x in self.m.wo_reads(7, self.m.SENT_LOG)], repr(bad))
    def test_d1_a_changes_with_a_bad_ts_is_latest_and_blocks(self):
        R = "READ 7 %s " % H8
        for bad in ("abc", None, "12:30", 1e999):
            with self.subTest(ts=repr(bad)):
                miss = self.gate((5, "hawkeye", R + "APPROVE"), (bad, "x", R + "CHANGES"))
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, repr(bad))
    def test_d1_an_approve_with_a_bad_ts_counts_for_nothing_newer(self):
        R = "READ 7 %s " % H8
        miss = self.gate(("abc", "hawkeye", R + "APPROVE"), (5, "x", R + "CHANGES"))
        self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss)
    def test_d2_a_changes_before_an_approve_on_one_line_is_kept(self):
        R = "READ 7 %s " % H8
        for sep in (" x ", " x\r", " x\u2028", " x\x0b", " x\x85"):
            with self.subTest(sep=repr(sep)):
                t = R + "CHANGES" + sep + R + "APPROVE"
                self.assertIn("CHANGES", [x[2] for x in self.reads("hawkeye", t)], repr(t))
                self.assertEqual([x[2] for x in self.reads("hawkeye", t)].count("CHANGES"), 1, repr(t))
class Trailing(Base):
    """Row 1938 round 3: (a)(b) an APPROVE with trailing text, (c) a CHANGES that is not matched."""
    def test_ab_an_approve_with_a_contradicting_tail_is_refused(self):
        R = "READ 7 %s " % H8
        for bad in ("APPROVE, not yet", "APPROVE: but CHANGES needed", "APPROVE. not yet", "APPROVE. APPROVE", "APPROVE. APPROVE not", "APPROVE, however wait", "APPROVE unless X"):
            self.assertEqual(self.reads("hawkeye", R + bad), [], bad)
        for ok in ("APPROVE ok", "APPROVE: looks good", "APPROVE.", "APPROVE"):
            self.assertEqual(len(self.reads("hawkeye", R + ok)), 1, ok)
    def test_c_a_changes_in_odd_form_blocks(self):
        R = "READ 7 %s " % H8
        for t in (R + "changes x", R + "Changes x", "READ  7  " + H8 + "  CHANGES", "READ\u00a07\u00a0" + H8 + "\u00a0CHANGES", "READ 7 " + H8 + "\u2028CHANGES", "READ 7 " + H8 + "\tCHANGES", R + "**CHANGES** x", R + "`CHANGES` x", "**" + R + "CHANGES**", "> " + R + "CHANGES"):
            with self.subTest(text=repr(t)):
                miss = self.gate((100, "hawkeye", R + "APPROVE ok"), (101, "stark", t))
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, repr(t))
    def test_c_approve_is_not_normalised(self):
        R = "READ 7 %s " % H8
        for t in ("READ  7 %s APPROVE" % H8, "READ\u00a07\u00a0%s\u00a0APPROVE" % H8, R + "approve", "**" + R + "APPROVE", R + "**APPROVE**", "READ 7 %s\tAPPROVE" % H8):
            self.assertEqual(self.reads("hawkeye", t), [], repr(t))
class Round4(Base):
    """Row 1938 round 4: CHANGES fail-opens (zero-width chars, upper-case sha, READ: / READ # forms) and an APPROVE tail that is fail closed."""
    def blocks(self, t):
        miss = self.gate((100, "hawkeye", "READ 7 %s APPROVE ok" % H8), (101, "stark", t))
        self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, repr(t))
    def test_zero_width_chars_do_not_hide_a_changes(self):
        for z in ("\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u2060", "\ufeff", "\u00ad"):
            for t in ("READ 7 %s CHAN%sGES x" % (H8, z), "RE%sAD 7 %s CHANGES x" % (z, H8), "READ 7%s%s CHANGES" % (z, " " + H8), "READ 7 %s%s CHANGES" % (H8[:4] + z, H8[4:])):
                with self.subTest(text=repr(t)): self.blocks(t)
    def test_an_upper_case_sha_changes_blocks_the_lower_case_head(self):
        for t in ("READ 7 AAAAAAAA CHANGES x", "READ 7 AaAaAaAa changes"): self.blocks(t)
    def test_read_colon_and_read_hash_forms_block(self):
        for t in ("READ: 7 %s CHANGES x" % H8, "READ #7 %s CHANGES x" % H8, "READ: #7 %s CHANGES" % H8, "READ # 7 %s CHANGES" % H8): self.blocks(t)
    def test_an_approve_with_a_negating_or_odd_tail_is_refused(self):
        R = "READ 7 %s " % H8
        for bad in ("APPROVE nope", "APPROVE dont merge", "APPROVE don't merge", "APPROVE after fixes only", "APPROVE ... reject", "APPROVE (wrong sha)", "APPROVE revoked", "APPROVE needs a fix", "APPROVE stale", "APPROVE never", "APPROVE until CI", "APPROVE [x]", "APPROVE \u2026 later", "APPROVE one two three four five six seven eight nine ten eleven twelve thirteen", "APPROVE \"quoted\"", "APPROVE a/b", "APPROVE caf\u00e9"):
            with self.subTest(text=bad): self.assertEqual(self.reads("hawkeye", R + bad), [], bad)
    def test_a_plain_approve_tail_still_counts(self):
        R = "READ 7 %s " % H8
        for ok in ("APPROVE ok", "APPROVE: looks good", "APPROVE.", "APPROVE tests pass", "APPROVE clean, ci_scan clean", "APPROVE one two three four five six seven eight nine ten eleven twelve"):
            with self.subTest(text=ok): self.assertEqual(len(self.reads("hawkeye", R + ok)), 1, ok)
class Round5(Base):
    """Row 1938 round 5 (own hostile probes): full-width CHANGES, a longer sha, an over-long APPROVE tail."""
    def test_a_fullwidth_changes_blocks(self):
        miss = self.gate((100, "hawkeye", "READ 7 %s APPROVE ok" % H8), (101, "stark", "\uff32\uff25\uff21\uff24 7 %s \uff23\uff28\uff21\uff2e\uff27\uff25\uff33 x" % H8))
        self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss)
    def test_a_changes_with_a_longer_sha_blocks_the_head(self):
        for sha in (H8 + "a", HEAD, (H8 + "a" * 32).upper()):
            with self.subTest(sha=sha):
                miss = self.gate((100, "hawkeye", "READ 7 %s APPROVE ok" % H8), (101, "stark", "READ 7 %s CHANGES x" % sha))
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss)
    def test_an_approve_does_not_take_a_longer_sha(self):
        self.assertEqual(self.reads("hawkeye", "READ 7 %sa APPROVE ok" % H8), [])
    def test_an_over_long_approve_tail_is_refused(self):
        self.assertEqual(self.reads("hawkeye", "READ 7 %s APPROVE %s" % (H8, "x" * 300)), [])
class Round6(Base):
    """Row 1938 round 6 (hostile read D1-D7): a huge ts string drops every read, odd ts values, READ 07, more withdrawal words, a raw non-ASCII log."""
    MISS = "latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8
    R = "READ 7 %s " % H8
    def raw(self, *recs):
        with open(self.m.SENT_LOG, "w", encoding="utf-8") as f:
            for r in recs: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return self.m.stage7_check(row(), dict(stage=7), by="x", now=1_800_000_000)[1]
    def test_d1_a_5000_digit_ts_string_does_not_drop_the_other_reads(self):
        for bad in ("9" * 5000, "-" + "9" * 5000, " " + "1" * 19 + " "):
            with self.subTest(n=len(bad)):
                self.assertIn(self.MISS, self.gate((5, "hawkeye", self.R + "APPROVE ok"), (bad, "hawkeye", self.R + "APPROVE"), (6, "stark", self.R + "CHANGES x")), len(bad))
    def test_d1_a_changes_with_a_5000_digit_ts_string_or_number_blocks(self):
        self.assertIn(self.MISS, self.gate((5, "hawkeye", self.R + "APPROVE ok"), ("9" * 5000, "stark", self.R + "CHANGES x")))
        with open(self.m.SENT_LOG, "w") as f:
            f.write(json.dumps({"ts": 5, "from": "hawkeye", "text": self.R + "APPROVE ok"}) + "\n")
            f.write('{"ts": ' + "9" * 5000 + ', "from": "stark", "text": "' + self.R + 'CHANGES x"}\n')
        self.assertIn(self.MISS, self.m.stage7_check(row(), dict(stage=7), by="x", now=1_800_000_000)[1])
    def test_d1_wo_ts_never_raises(self):
        for v in ("9" * 5000, 10 ** 5000, 1e300, float("nan"), float("inf"), -1e300, "1e5", "\u0661\u0662", object()):
            with self.subTest(v=type(v).__name__): self.m.wo_ts(v, 0)
    def test_d3_an_approve_with_a_far_future_ts_is_not_newest(self):
        for ts in (10 ** 18, 1e300, 4102444801, "9" * 18):
            with self.subTest(ts=ts):
                self.assertIn(self.MISS, self.gate((100, "stark", self.R + "CHANGES x"), (ts, "hawkeye", self.R + "APPROVE ok")))
    def test_d4_a_changes_with_a_negative_ts_blocks(self):
        for ts in (-1, -1.5, "-1", "-3"):
            with self.subTest(ts=ts):
                self.assertIn(self.MISS, self.gate((5, "hawkeye", self.R + "APPROVE ok"), (ts, "stark", self.R + "CHANGES x")))
    def test_d5_a_changes_with_a_leading_zero_pr_blocks_but_an_approve_does_not_count(self):
        self.assertIn(self.MISS, self.gate((5, "hawkeye", self.R + "APPROVE ok"), (6, "stark", "READ 07 %s CHANGES" % H8)))
        self.assertEqual(self.reads("hawkeye", "READ 07 %s APPROVE" % H8), [])
    def test_d6_more_withdrawal_words_refuse_an_approve(self):
        for w in ("rejected", "rejecting", "withdrawn", "withdrew", "revert", "reverted", "cant", "cannot", "can't", "broken", "ignore", "stop", "stopped", "without", "incomplete", "change", "changed", "nothing", "none", "fail", "failed", "failing", "red", "bad", "hold", "Rejected", "WITHDRAWN"):
            with self.subTest(w=w): self.assertEqual(self.reads("hawkeye", self.R + "APPROVE " + w + " ok"), [], w)
        for ok in ("APPROVE ok", "APPROVE tests pass", "APPROVE credit shred"):
            self.assertEqual(len(self.reads("hawkeye", self.R + ok)), 1, ok)
    def test_d7_a_raw_non_ascii_log_still_shows_a_changes(self):
        for t in ("RE\u200bAD 7 %s CHANGES" % H8, "\uff32\uff25\uff21\uff24 7 %s \uff23\uff28\uff21\uff2e\uff27\uff25\uff33 x" % H8, "R\u200bEAD 7 %s CH\u200bANGES" % H8):
            with self.subTest(t=t):
                self.assertIn(self.MISS, self.raw({"ts": 5, "from": "hawkeye", "text": self.R + "APPROVE ok"}, {"ts": 6, "from": "stark", "text": t}))
class ReaderRound(Base):
    """Reader round (read of 6f652220): a huge digit ts, more invisible characters, raw non-ASCII lines, more CHANGES forms."""
    def blocks(self, t):
        miss = self.gate((100, "hawkeye", "READ 7 %s APPROVE ok" % H8), (101, "stark", t))
        self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss, repr(t))
    def test_a_huge_digit_string_ts_never_raises_and_a_changes_counts(self):
        R = "READ 7 %s " % H8
        for n in (4300, 4301, 5000, 20000):
            with self.subTest(digits=n):
                big = "9" * n
                self.assertEqual(self.m.wo_ts(big, "bad"), "bad")
                self.log((big, "hawkeye", R + "APPROVE"), (1, "x", R + "CHANGES"))
                self.assertIn("CHANGES", [x[2] for x in self.m.wo_reads(7, self.m.SENT_LOG)])
                miss = self.gate((5, "hawkeye", R + "APPROVE"), (big, "x", R + "CHANGES"))
                self.assertIn("latest read on head %s of PR 7 is CHANGES, not APPROVE" % H8, miss)
    def test_a_normal_digit_ts_still_counts(self):
        self.assertEqual(self.m.wo_ts("1800000000", "bad"), 1800000000)
    def test_more_invisible_characters_do_not_hide_a_changes(self):
        zs = ["\u202a", "\u202b", "\u202c", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069", "\u2061", "\u2062", "\u2063", "\u2064", "\u180e", "\u034f", "\ufe0f", "\U000e0001", "\U000e0041", "\U000e007f", "\x00", "\x01", "\x07", "\x1b", "\x7f"]
        for z in zs:
            for t in ("READ 7 %s CHAN%sGES x" % (H8, z), "RE%sAD 7 %s CHANGES x" % (z, H8), "READ 7 %s%s CHANGES" % (H8[:4] + z, H8[4:]), "READ 7%s %s CHANGES" % (z, H8)):
                with self.subTest(text=repr(t)): self.blocks(t)
    def test_a_raw_non_ascii_line_is_not_skipped_by_the_prefilter(self):
        R = "READ 7 %s " % H8
        recs = [{"ts": 100, "from": "hawkeye", "text": R + "APPROVE ok"}, {"ts": 101, "from": "stark", "text": "\uff32\uff25\uff21\uff24 7 %s \uff23\uff28\uff21\uff2e\uff27\uff25\uff33 x" % H8}, {"ts": 102, "from": "stark", "text": "r\u00e9sum\u00e9 \u212a READ 7 %s CHANGES" % H8}]
        with open(self.m.SENT_LOG, "w", encoding="utf-8") as f:
            for r in recs: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        self.assertEqual([x[2] for x in self.m.wo_reads(7, self.m.SENT_LOG)].count("CHANGES"), 2)
        self.assertTrue(any(ord(ch) > 127 for ch in open(self.m.SENT_LOG, encoding="utf-8").read()))
    def test_a_changes_for_pr_07_or_arabic_indic_digits_blocks(self):
        for t in ("READ 07 %s CHANGES x" % H8, "READ 0007 %s CHANGES" % H8, "READ \u0667 %s CHANGES x" % H8, "READ #\u0660\u0667 %s CHANGES" % H8): self.blocks(t)
    def test_request_changes_blocks(self):
        for t in ("READ 7 %s REQUEST CHANGES" % H8, "READ 7 %s request changes x" % H8, "READ 7 %s REQUESTED CHANGES" % H8, "READ 7 %s REQUEST  CHANGES" % H8): self.blocks(t)
    def test_a_huge_pr_number_does_not_drop_reads(self):
        R = "READ 7 %s " % H8
        self.log((1, "hawkeye", "READ %s %s CHANGES" % ("9" * 5000, H8)), (2, "x", R + "CHANGES"))
        self.assertIn("CHANGES", [x[2] for x in self.m.wo_reads(7, self.m.SENT_LOG)])
if __name__ == "__main__": unittest.main()
