"""Row 2143: the live head source for row branches. A fake reader stands in for Dum-E (reader(repo, branch) -> the Dum-E reply {status, detail}); nothing real is read.
LIMIT: the live Dum-E commit.get layout (detail.sha) is taken from daily_cut's reads, not run here."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import entry_check, head_source as hs  # noqa: E402

SHA = "ab12" * 10
REPO = "insyncalan/bifrost-2.0"


class Fake:
    def __init__(self, branches=None, raises=None, out=None):
        self.branches, self.raises, self.out, self.calls = branches or {}, raises, out, []

    def __call__(self, repo, branch):
        self.calls.append((repo, branch))
        if self.raises:
            raise self.raises
        if self.out is not None:
            return self.out
        if branch in self.branches:
            return {"status": "done", "detail": {"ref": branch, "sha": self.branches[branch]}}
        return {"status": "error", "detail": {"error": "not found"}}


class HeadSource(unittest.TestCase):
    def test_head_source_returns_the_live_sha(self):
        r = Fake({"row-2082": SHA})
        out = hs.read_heads(["2082"], r, REPO)
        self.assertEqual(out["2082"], {"ticket": "2082", "branch": "row-2082", "sha": SHA, "note": None})
        self.assertEqual(r.calls, [(REPO, "row-2082")])

    def test_head_source_missing_branch_is_not_checked_for_that_row_only(self):
        out = hs.read_heads(["2082", "2115", "2120"], Fake({"row-2082": SHA, "row-2120": "cd34" * 10}), REPO)
        self.assertIsNone(out["2115"]["sha"])
        self.assertTrue(out["2115"]["note"].startswith("NOT CHECKED"))
        self.assertEqual((out["2082"]["sha"], out["2120"]["sha"]), (SHA, "cd34" * 10))
        self.assertIsNone(out["2082"]["note"])

    def test_head_source_missing_branch_is_not_checked_for_that_row(self):
        self.test_head_source_missing_branch_is_not_checked_for_that_row_only()

    def test_head_source_unreadable_is_not_checked(self):
        for r in (Fake(raises=OSError("dume down")), Fake(out=None), Fake(out={"status": "queued"}), Fake(out={"status": "done", "detail": None}),
                  Fake(out={"status": "done", "detail": {}}), Fake(out={"status": "done", "detail": {"sha": ""}})):
            out = hs.read_heads(["2082"], r, REPO)["2082"]
            self.assertIsNone(out["sha"])
            self.assertTrue(out["note"].startswith("NOT CHECKED"), out)
            self.assertNotIn("no change", out["note"].lower())

    def test_hostile_sha_shapes_are_not_checked(self):
        for bad in ("abc", "AB12" * 10, "g" * 40, SHA + "0", " " + SHA, SHA + "\n", 12345, ["x"], None):
            out = hs.read_heads(["2082"], Fake(out={"status": "done", "detail": {"sha": bad}}), REPO)["2082"]
            self.assertIsNone(out["sha"], repr(bad))
            self.assertTrue(out["note"].startswith("NOT CHECKED"))

    def test_hostile_ticket_names_are_refused_and_never_sent(self):
        r = Fake({"row-1": SHA})
        out = hs.read_heads(["1", "../x", "row-1", "1 2", "", "12a", None, "٣"], r, REPO)
        self.assertEqual(r.calls, [(REPO, "row-1")])
        self.assertEqual(out["1"]["sha"], SHA)
        self.assertEqual([k for k in out if k != "1" and out[k]["sha"]], [])
        self.assertTrue(all(v["note"].startswith("NOT CHECKED") for k, v in out.items() if k != "1"))

    def test_many_rows_one_failing_leaves_the_others_untouched(self):
        ts = [str(2000 + i) for i in range(60)]
        have = {"row-%s" % t: ("%040x" % (int(t) * 7)) for t in ts if t != "2030"}
        out = hs.read_heads(ts, Fake(have), REPO)
        self.assertEqual([t for t in ts if out[t]["sha"] is None], ["2030"])
        self.assertTrue(all(out[t]["sha"] == have["row-" + t] for t in ts if t != "2030"))

    def test_a_row_that_raises_does_not_stop_the_next(self):
        def r(repo, branch):
            if branch == "row-1":
                raise RuntimeError("boom")
            return {"status": "done", "detail": {"sha": SHA}}
        out = hs.read_heads(["1", "2"], r, REPO)
        self.assertIsNone(out["1"]["sha"])
        self.assertEqual(out["2"]["sha"], SHA)

    def test_entry_check_uses_the_head_source(self):
        facts = {"ticket": "2082", "pickup": {"by": "Jarvis", "quote": "q", "actor": "relay", "time": "t", "pr": None}}
        res = hs.entry_for_stage2("2082", Fake({"row-2082": SHA}), REPO, lambda t, head: dict(facts, head=head), entry_check.entry_check)
        self.assertIn(res["result"], ("pass", "fail"))
        self.assertEqual(res["head"], SHA)
        # no sha: no entry result is invented, the row says NOT CHECKED
        nc = hs.entry_for_stage2("2082", Fake(), REPO, lambda t, head: dict(facts, head=head), entry_check.entry_check)
        self.assertEqual(nc["result"], "not checked")
        self.assertTrue(nc["note"].startswith("NOT CHECKED"))

    def test_head_source_is_read_only_via_dume(self):
        ops, pays = [], []
        def client(op, repo, target, payload, requester, key, **kw):
            ops.append(op)
            pays.append((target, payload))
            return {"status": "done", "detail": {"sha": SHA}}
        r = hs.dume_reader(client)
        hs.read_heads(["1", "2"], r, REPO)
        self.assertEqual(ops, ["commit.get", "commit.get"])
        self.assertEqual(pays, [("row-1", {"ref": "row-1"}), ("row-2", {"ref": "row-2"})])
        self.assertTrue(set(ops) <= hs.READ_OPS)
        src = ""
        for p in (("engine", "bifrost", "head_source.py"), ("tools", "head_source.py")):
            with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
                src += fh.read()
        for bad in ("subprocess", "os.system", "git.ref.create", "\"gh\"", "'gh'", "requests", "urllib", ".write(", "open("):
            self.assertNotIn(bad, src, bad)

    def test_noop_is_not_a_read(self):
        out = hs.read_heads(["2082"], Fake(out={"status": "noop", "detail": {"sha": SHA}}), REPO)["2082"]
        self.assertIsNone(out["sha"])
        self.assertTrue(out["note"].startswith("NOT CHECKED"))

    def test_as_head_reader_returns_the_sha(self):
        r = Fake({"row-2082": SHA})
        self.assertEqual(hs.as_head_reader(r, REPO)("2082", {"pr": None}), SHA)
        self.assertEqual(r.calls, [(REPO, "row-2082")])

    def test_as_head_reader_unreadable_gives_none_never_a_sha(self):
        for r in (Fake(), Fake(raises=OSError("x")), Fake(out={"status": "noop", "detail": {"sha": SHA}}), Fake(out={"status": "done", "detail": {"sha": "zz"}})):
            self.assertIsNone(hs.as_head_reader(r, REPO)("2082", {}))
        self.assertIsNone(hs.as_head_reader(Fake({"row-1": SHA}), REPO)("../x", {}))

    def test_cli_dry_with_a_fake_source_prints_and_writes_nothing(self):
        import head_source as cli
        out = cli.run(["2082", "9x"], Fake({"row-2082": SHA}), REPO)
        self.assertEqual(out["rows"]["2082"]["sha"], SHA)
        self.assertEqual(out["exit"], 2)      # one row NOT CHECKED
        self.assertEqual(cli.run(["2082"], Fake({"row-2082": SHA}), REPO)["exit"], 0)


if __name__ == "__main__":
    unittest.main()
