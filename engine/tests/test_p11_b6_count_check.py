"""P11 step B6 (docs/p11-cutover/steps.md): the count a page shows equals the ledger's own count. `cutover_day.py b6-count-check LEDGER.db [--panel panel.json] [--release release.json]`
reads the two files views_build.py writes (panel.json: one entry per ticket under `tickets`; release.json: the rows of every release line under `rels`, the number views_build prints as
"N rows written") and the ledger's own count (the ticket_state rows, the number `dume selfcheck` prints as "N ticket(s)"). Read-only, nothing written. Exit 0 equal, 1 a page differs, 2 not checked.
The look by eye at the live pages stays; this is only the number. Run: cd engine/tests && python3 -m unittest test_p11_b6_count_check"""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))


def tree(root):
    return {str(p.relative_to(root)): hashlib.md5(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class B6(unittest.TestCase):
    def setUp(self):
        import cutover_day
        from bifrost import dume
        self.tool, self.dume = cutover_day, dume
        self.tmp = tempfile.TemporaryDirectory(prefix="p11b6-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ledger = self.root / "ledger.db"
        self.make(self.ledger, 3)

    def make(self, path, n):
        gw = self.dume.Gateway(str(path), now=lambda: 1795000000 + n)
        try:
            for i in range(1, n + 1):
                got = gw.append({"ticket": str(i), "seq": 1, "source": "engine", "source_id": "t-%d" % i, "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                                 "actor": "dume-bot", "role": "Engine", "ts": 1795000000 + i})
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def panel(self, n, name="panel.json"):
        p = self.root / name
        p.write_text(json.dumps({"at": 1, "tickets": {str(i): {"ticket": str(i)} for i in range(1, n + 1)}}))
        return p

    def release(self, sizes, name="release.json"):
        p = self.root / name
        p.write_text(json.dumps({"at": 1, "rels": {"v%d" % k: [{"id": j} for j in range(s)] for k, s in enumerate(sizes)}}))
        return p

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.tool.main(["b6-count-check"] + [str(a) for a in args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_both_pages_equal_to_the_ledger_count_exit_0(self):
        code, out, _ = self.run_tool(self.ledger, "--panel", self.panel(3), "--release", self.release([2, 1]))
        self.assertEqual(code, 0, out)
        self.assertIn("OK panel: shows 3, dume 3", out)
        self.assertIn("OK release: shows 3, dume 3", out)
        self.assertLess(out.index("panel"), out.index("release"))

    def test_one_page_alone_is_checked_alone(self):
        code, out, _ = self.run_tool(self.ledger, "--panel", self.panel(3))
        self.assertEqual((code, "release" in out), (0, False), out)

    def test_a_page_off_by_one_exit_1_names_the_page_and_both_numbers(self):
        for shown, word in ((4, "4"), (2, "2")):
            code, out, _ = self.run_tool(self.ledger, "--panel", self.panel(3), "--release", self.release([shown]))
            self.assertEqual(code, 1, out)
            self.assertIn(f"FAIL release: shows {word}, dume 3", out)
            self.assertIn("OK panel: shows 3, dume 3", out)

    def test_the_panel_off_by_one_is_named_panel(self):
        code, out, _ = self.run_tool(self.ledger, "--panel", self.panel(4), "--release", self.release([3]))
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL panel: shows 4, dume 3", out)
        self.assertNotIn("FAIL release", out)

    def test_a_missing_page_file_exit_2_not_checked(self):
        code, out, _ = self.run_tool(self.ledger, "--panel", self.root / "nope.json")
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED panel", out)
        self.assertNotIn("OK", out)

    def test_no_page_named_exit_2(self):
        self.assertEqual(self.run_tool(self.ledger)[0], 2)

    def test_a_missing_ledger_exit_2(self):
        code, out, _ = self.run_tool(self.root / "none.db", "--panel", self.panel(3))
        self.assertEqual(code, 2, out)
        self.assertIn("is not there", out)
        self.assertFalse((self.root / "none.db").exists())

    def test_a_ledger_that_is_not_a_database_exit_2(self):
        junk = self.root / "junk.db"
        junk.write_text("this is not a database " * 20)
        code, out, _ = self.run_tool(junk, "--panel", self.panel(3))
        self.assertEqual(code, 2, out)
        self.assertIn("cannot be counted", out)

    def test_a_file_that_is_not_the_views_format_exit_2(self):
        for name, body in (("a.json", "not json"), ("b.json", "[]"), ("c.json", '{"tickets": 3}'), ("d.json", '{"rels": {"v": 3}}'), ("e.json", '{"other": 1}')):
            f = self.root / name
            f.write_text(body)
            for flag in ("--panel", "--release"):
                code, out, _ = self.run_tool(self.ledger, flag, f)
                self.assertEqual(code, 2, (name, flag, out))
                self.assertIn("NOT CHECKED", out)

    def test_a_bad_page_does_not_hide_a_fail_and_a_fail_wins_the_exit_code(self):
        code, out, _ = self.run_tool(self.ledger, "--panel", self.root / "nope.json", "--release", self.release([5]))
        self.assertEqual(code, 1, out)
        self.assertIn("NOT CHECKED panel", out)
        self.assertIn("FAIL release: shows 5, dume 3", out)

    def test_an_empty_ledger_and_empty_pages_are_equal_at_zero(self):
        empty = self.root / "empty.db"
        self.make(empty, 0)
        code, out, _ = self.run_tool(empty, "--panel", self.panel(0), "--release", self.release([]))
        self.assertEqual(code, 0, out)
        self.assertIn("shows 0, dume 0", out)

    def test_the_count_is_the_ledger_ticket_state_count_not_the_event_count(self):
        gw = self.dume.Gateway(str(self.ledger), now=lambda: 1795000100)
        try:
            self.assertEqual(gw.append({"ticket": "1", "seq": 2, "source": "engine", "source_id": "t-1b", "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                                        "actor": "dume-bot", "role": "Engine", "ts": 1795000100})["status"], "accepted")
        finally:
            gw.close()
        code, out, _ = self.run_tool(self.ledger, "--panel", self.panel(3))
        self.assertEqual(code, 0, out)

    def test_the_ledger_and_its_folder_are_not_modified(self):
        before = tree(self.root)
        md5 = hashlib.md5(self.ledger.read_bytes()).hexdigest()
        panel, rel = self.panel(3), self.release([3])
        before = tree(self.root)
        for args in ((self.ledger, "--panel", panel, "--release", rel), (self.ledger, "--panel", self.panel(9, "p9.json"))):
            self.run_tool(*args)
            self.run_tool(*args[:1], "--release", self.root / "nope.json")
        after = tree(self.root)
        self.assertEqual(hashlib.md5(self.ledger.read_bytes()).hexdigest(), md5)
        self.assertEqual({k: v for k, v in after.items() if k in before}, before)
        self.assertEqual(set(after) - set(before), {"p9.json"})       # nothing new beside the file this test made

    def test_a_non_empty_wal_beside_the_ledger_is_not_checked_and_left_alone(self):
        wal = Path(str(self.ledger) + "-wal")
        wal.write_bytes(b"x" * 32)
        before = tree(self.root)
        code, out, _ = self.run_tool(self.ledger, "--panel", self.panel(3))
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertNotIn("OK", out)
        after = tree(self.root)
        self.assertEqual({k: v for k, v in after.items() if k != "panel.json"}, before)

    def test_the_count_comes_from_the_real_views_build_files(self):
        sys.path.insert(0, str(ENGINE / "tower"))
        import views_build
        out_dir = self.root / "views"
        views_build.build_all(str(self.ledger), str(out_dir), now=1795000200)
        code, out, _ = self.run_tool(self.ledger, "--panel", out_dir / "panel.json", "--release", out_dir / "release.json")
        self.assertEqual(code, 0, out)
        self.assertIn("shows 3, dume 3", out)


class Docs(unittest.TestCase):
    def test_steps_and_runbook_say_the_count_compare_exists_and_the_look_stays(self):
        root = ENGINE.parent / "docs"
        for f in ("p11-cutover/steps.md", "p11-live-steps/runbook.md"):
            rows = [r for r in (root / f).read_text(encoding="utf-8").splitlines() if r.startswith("| B6 |")]
            self.assertEqual(len(rows), 1, f)
            self.assertIn("b6-count-check", rows[0], f)
            self.assertIn("by eye", rows[0], f)


if __name__ == "__main__":
    unittest.main()
