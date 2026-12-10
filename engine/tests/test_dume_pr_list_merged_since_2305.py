"""Row 2305 (tower half): Dum-E `pr.list` takes an optional payload key `merged_since` (ISO 'YYYY-MM-DDTHH:MM:SSZ', only with state closed).
With it, op_pr_list_state keeps only the rows whose merged_at is at or after it BEFORE the cut check, so a bulk touch of ~2000 closed PRs does not trip result_rows_cut when only a few merged in the window.
Without it the reply is byte-identical to today. `since` (updated_at) is still sent by the caller and stays the paging stop.
Base: the pinned live tower files in tower-patch/fixtures (sha256 checked) + tower-patch/dume_ledger_setpr_replace_closed.patch = the live tower copies of 09-12 17:21Z (sha256 of the four results checked below).
Patched tree = that base + tower-patch/dume_pr_list_merged_since.patch, applied with `patch -p1` (no fuzz, no offset). Fake client, no NATS, no GitHub. A missing `patch` program is an error, never a skip."""
import hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, types, unittest

HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
BASE = {"dume_cli.py": ("dume_cli.live-7d0c6d09.py", "7d0c6d09"), "dume_queue.py": ("dume_queue.live-b2518bdb.py", "b2518bdb"), "dume_consumer.py": ("dume_consumer.live-4eb1fcb0.py", "4eb1fcb0"), "ledger_cmds.py": ("ledger_cmds.live-a9f01612.py", "a9f01612")}
LIVE_AFTER_2296 = {"dume_cli.py": "31ad57ee", "dume_queue.py": "86e67583", "dume_consumer.py": "becc9140", "ledger_cmds.py": "41177b83"}   # the live tower files, 09-12 17:21Z
P2296 = os.path.join(TP, "dume_ledger_setpr_replace_closed.patch"); P2305 = os.path.join(TP, "dume_pr_list_merged_since.patch")
REPO = "insyncalan/clark"; SINCE = "2026-12-08T09:00:00Z"; MSINCE = "2026-12-08T09:00:00Z"
MODS = ("dume_queue", "dume_consumer", "gh_shared", "ledger_guard")


def sha(path):
    with open(path, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


def build(patches):
    """-> (tmp dir, dume_queue module, dume_consumer module) for the base + patches"""
    tmp = tempfile.mkdtemp()
    for name, (src, pre) in BASE.items():
        assert sha(os.path.join(FX, src)).startswith(pre), "%s is not the pinned file" % src
        shutil.copy(os.path.join(FX, src), os.path.join(tmp, name))
    for p in patches:
        assert os.path.isfile(p), "%s is missing" % p
        r = subprocess.run(["patch", "-p1", "-i", p], cwd=tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, p + "\n" + r.stdout + r.stderr
        if p == P2296:
            for name, pre in LIVE_AFTER_2296.items(): assert sha(os.path.join(tmp, name)).startswith(pre), "%s is not the live tower file" % name
    for m in MODS: sys.modules.pop(m, None)
    sys.path.insert(0, tmp)
    try:
        sys.modules["gh_shared"] = types.ModuleType("gh_shared"); sys.modules["ledger_guard"] = types.ModuleType("ledger_guard")
        Q = importlib.import_module("dume_queue"); C = importlib.import_module("dume_consumer")
    finally: sys.path.remove(tmp)
    for m in MODS: sys.modules.pop(m, None)
    return tmp, Q, C


def gh_pr(n, updated, merged, title=None):
    return dict(number=n, title=title or "Row %d: a change to the thing %s" % (n, "x" * 40), state="closed", draft=False, head={"sha": "%040x" % n, "ref": "row-%d" % n}, base={"ref": "main"}, mergeable=None, mergeable_state=None,
                created_at="2026-11-01T00:00:00Z", labels=[], updated_at=updated, closed_at=updated, merged_at=merged, merge_commit_sha="%040x" % (n + 1), html_url="https://github.com/%s/pull/%d" % (REPO, n), body="body of %d " % n + "y" * 120)


class Call: link = None


class Client:
    """the consumer's reader: 100 rows per page, a Link header while more pages follow, every read counted"""
    dry = False
    def __init__(self, prs): self.prs, self.reads, self.call = prs, 0, Call()
    def read(self, path):
        self.reads += 1; page = int(path.rsplit("page=", 1)[1]); got = self.prs[(page - 1) * 100:page * 100]
        self.call.link = '<x>; rel="next"' if page * 100 < len(self.prs) else ""
        return got


def stamp(i, base="2026-12-09T09:"):   # newest first: i = 0 is the newest; all inside the window (after SINCE)
    return "%s%02d:%02dZ" % (base, (i // 60) % 60, i % 60)


class Tree(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.dirs = []; c.saved = {m: sys.modules.get(m) for m in MODS}
        t, c.Q0, c.C0 = build([P2296]); c.dirs.append(t)          # the live tree, no row 2305 patch
        t, c.Q1, c.C1 = build([P2296, P2305]); c.dirs.append(t)   # the live tree + the row 2305 patch

    @classmethod
    def tearDownClass(c):
        for t in c.dirs: shutil.rmtree(t, ignore_errors=True)
        for m, v in c.saved.items():
            sys.modules.pop(m, None)
            if v is not None: sys.modules[m] = v

    def run_op(self, C, prs, **pl):
        p = dict(state="closed", since=SINCE, max_pages=24); p.update(pl); c = Client(prs); st, res = C.op_pr_list_state(c, REPO, 0, p); self.assertEqual(st, "done"); return res, c

    def bulk(self, total=2300, merged_in=12):
        """total closed PRs, all updated inside the window (newest first); merged_in of them merged inside the window, the rest merged 40 days ago or never"""
        out = []
        for i in range(total):
            m = stamp(i, "2026-12-09T08:") if i < merged_in else ("2026-10-30T10:00:00Z" if i % 2 else None)
            out.append(gh_pr(10000 + i, stamp(i), m))
        return out

    def req(self, **pl):
        p = dict(state="closed", since=SINCE); p.update(pl); return self.Q1.request("pr.list", REPO, 0, p, "jarvis", "")


class MergedSince(Tree):
    def test_t1_a_bulk_touch_does_not_hide_the_merged_prs(self):
        prs = self.bulk(2300, 12)
        old, _ = self.run_op(self.C0, prs); self.assertTrue(old["result_rows_cut"])   # the live defect: 2300 touched rows trip the cut
        res, _ = self.run_op(self.C1, prs, merged_since=MSINCE)
        self.assertEqual(len(res["prs"]), 12); self.assertIs(res["result_rows_cut"], False); self.assertEqual(res["count"], 12); self.assertEqual(res["rows_shown"], 12)
        self.assertEqual(sorted(r["number"] for r in res["prs"]), [10000 + i for i in range(12)]); self.assertIs(res["complete"], True); self.assertEqual(res["pages"], 23)
        self.assertEqual(res["merged_since"], MSINCE); self.assertEqual(res["rows_read"], 2300)

    def test_t2_a_pr_touched_in_the_window_but_merged_40_days_ago_is_dropped(self):
        prs = [gh_pr(1, "2026-12-09T09:30:00Z", "2026-10-30T10:00:00Z"), gh_pr(2, "2026-12-09T09:20:00Z", "2026-12-09T08:00:00Z"), gh_pr(3, "2026-12-09T09:10:00Z", None), gh_pr(4, "2026-12-09T09:00:00Z", MSINCE)]
        res, _ = self.run_op(self.C1, prs, merged_since=MSINCE)
        self.assertEqual([r["number"] for r in res["prs"]], [2, 4]); self.assertEqual(res["count"], 2)   # merged in the window kept (also exactly at the bound), old merge and never merged dropped
        self.assertEqual([r["number"] for r in json.loads(res["_data"]["prs.clark.closed"]["body"])], [2, 4])   # the store holds the same rows

    @staticmethod
    def fixed(res):   # the reply as JSON text; the store doc's fetched_at is the wall clock, the only field that differs between two runs
        r = json.loads(json.dumps(res)); [d.pop("fetched_at") for d in r["_data"].values()]; return json.dumps(r, sort_keys=True)

    def test_t3_without_merged_since_the_reply_is_byte_identical(self):
        for prs in (self.bulk(150, 12), self.bulk(2300, 12), self.bulk(0, 0)):
            old, c0 = self.run_op(self.C0, prs); new, c1 = self.run_op(self.C1, prs)
            self.assertEqual(self.fixed(old), self.fixed(new)); self.assertEqual(c0.reads, c1.reads)
            self.assertNotIn("merged_since", new); self.assertNotIn("rows_read", new)
        self.assertFalse(self.run_op(self.C1, self.bulk(150, 12))[0]["result_rows_cut"])
        big, _ = self.run_op(self.C1, self.bulk(2300, 12))
        self.assertIs(big["result_rows_cut"], True); self.assertEqual(big["rows_shown"], 300); self.assertEqual(big["count"], 2300)

    def test_t4_merged_since_with_state_open_all_or_a_bad_string_is_refused(self):
        ok = self.Q1.validate(self.req(merged_since=MSINCE)); self.assertEqual(ok["payload"]["merged_since"], MSINCE)
        self.Q1.validate(self.req())   # absent: as today
        bad = [dict(state="open", merged_since=MSINCE), dict(state="all", merged_since=MSINCE), dict(state=None, merged_since=MSINCE)] + [dict(merged_since=v) for v in
               ("yesterday", "2026-12-08", "2026-12-08T09:00:00", "2026-12-08 09:00:00Z", "2026-12-08T09:00:00.000Z", "2026-12-08T09:00:00+04:00", "", 20261208, True, ["2026-12-08T09:00:00Z"], "2026-12-08T09:00:00Z\n")]
        for pl in bad:
            req = self.req(**pl)
            if pl.get("state") is None: req["payload"].pop("state")
            with self.subTest(pl=pl), self.assertRaises(self.Q1.Invalid): self.Q1.validate(req)
        self.Q0.validate(self.Q0.request("pr.list", REPO, 0, dict(state="open", merged_since=MSINCE), "jarvis", ""))   # today the key is silently ignored: this is the gap the patch closes

    def test_t5_a_filtered_result_over_the_limit_keeps_result_rows_cut_true(self):
        prs = [gh_pr(20000 + i, stamp(i), stamp(i, "2026-12-08T10:"), title="t" * 100) for i in range(1800)]   # 1800 merged in the window: the filter drops none
        res, _ = self.run_op(self.C1, prs, merged_since=MSINCE)
        self.assertIs(res["result_rows_cut"], True); self.assertEqual(res["count"], 1800); self.assertEqual(res["rows_shown"], 300); self.assertEqual(len(res["prs"]), 300)
        part = prs[:100] + [dict(p, merged_at=None) for p in prs[100:]]
        res, _ = self.run_op(self.C1, part, merged_since=MSINCE); self.assertIs(res["result_rows_cut"], False); self.assertEqual(len(res["prs"]), 100)


class PatchFile(unittest.TestCase):
    def test_the_patch_touches_only_the_two_dume_files_in_the_tower_patch_format(self):
        with open(P2305) as f: t = f.read()
        heads = [l for l in t.splitlines() if l.startswith("diff ")]
        self.assertEqual(heads, ["diff -ruN a/dume_consumer.py b/dume_consumer.py", "diff -ruN a/dume_queue.py b/dume_queue.py"])


if __name__ == "__main__": unittest.main()
