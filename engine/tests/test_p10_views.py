"""P10 done contract (docs/implementation-plan.md, "P10 Board and panel views unchanged"): the release view and the panel are built from the read side of the new ledger,
views_check.py runs on that source and exits 0, and a side-by-side of 20 rows shows the same fields as the old view. One test per done box, plus the panel line and the no-board-write rule.
LIMIT: the old source on the tower is not reachable from tests, so "same as today" is shown against a fixture of the old view shape taken from facts_build.py, not against live data."""
import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

T0 = 1_795_000_000
HEAD = "a" * 40
OLD_HEAD = "b" * 40
VIEWS_CHECK = ENGINE / "tower" / "views_check.py"
OLD_FIELDS = ["id", "title", "stage", "owner", "pr", "prs", "closed", "gh_stage", "tagged", "src", "status", "in_project", "release"]   # the row of facts_build.derive()


def make_ledger(path, n=22):
    """A ledger database written through the gateway: n tickets; the even ones have a PR and checks. -> the facts each row was made from."""
    from bifrost import dume
    gw = dume.Gateway(path, now=lambda: T0, backup=False, catch_up=False)
    truth, ts = [], T0 - 100_000

    def put(t, seq, kind, stage=None, **kw):
        nonlocal ts
        ts += 10
        env = {"ticket": t, "seq": seq, "source": "github" if kind.endswith("RESULT") or kind == "PR_OPENED" else "engine", "source_id": f"{t}-{seq}", "event": dict({"kind": kind}, **kw.pop("event", {})),
               "actor": "dume-bot", "role": "Engine", "ts": ts, "stage": stage}
        env.update(kw)
        env = {k: v for k, v in env.items() if v is not None}
        r = gw.append(env)
        assert r["status"] == "accepted", r
    for i in range(n):
        t = str(3000 + i)
        row = {"id": 3000 + i, "title": f"Row {i} title", "owner": f"lead-{i % 3}", "release": f"1.{i % 2 + 2}.0", "pr": "", "stage": 0}
        put(t, 1, "TICKET_CREATED", 0, event={"title": row["title"], "owner": row["owner"], "release": row["release"]})
        if i % 2 == 0:
            row.update(pr=4000 + i, stage=3)
            put(t, 2, "PR_OPENED", 3, head=HEAD, event={"pr": row["pr"]})
            put(t, 3, "CI_RESULT", head=HEAD, result="fail", run_id="1", finished_ts=ts - 5, event={"check": "Tests passed"})       # an older run of the same check
            put(t, 4, "CI_RESULT", head=HEAD, result="pass", run_id="2", finished_ts=ts + 5, evidence="https://ci/2", event={"check": "Tests passed"})
        if i == 2:
            put(t, 5, "CI_RESULT", head=HEAD, run_id="3", event={"check": "nocards"})                                              # no result recorded
        truth.append(row)
    gw.close()
    return truth


def old_view(truth, now):
    """The old release.json of facts_build.build() for these rows: its keys, its row fields (old stage numbers; no board snapshot, so status None)."""
    rels = {}
    for r in truth:
        line = r["release"][:3]
        pr = r["pr"] or ""
        rels.setdefault(line, []).append(dict(id=r["id"], title=r["title"], stage=r["stage"] + 1, owner=r["owner"], pr=pr, prs=[pr] if pr else [], closed=False,
                                              gh_stage=3 if pr else 1, tagged=False, src="PR %d open" % pr if pr else "release.json", status=None, in_project=False, release=r["release"]))
    return dict(at=now, rels=rels)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="p10-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        self.out = os.path.join(self.tmp.name, "views")
        os.mkdir(self.out)
        self.truth = make_ledger(self.db)
        import views_build
        import views_check
        self.vb, self.vc = views_build, views_check

    def rows(self, view):
        return {r["id"]: r for v in view["rels"].values() for r in v}


class P10Views(Case):
    def test_views_check_on_the_new_source_exits_0_when_the_views_were_just_built(self):
        self.vb.build_all(self.db, self.out)
        p = subprocess.run([sys.executable, str(VIEWS_CHECK), "--db", self.db, "--views", self.out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("FAIL", p.stdout)

    def test_views_check_exits_1_for_a_stale_view_and_for_a_view_that_disagrees_with_the_read_api(self):
        self.vb.build_all(self.db, self.out, now=T0)
        self.assertEqual(self.vc.main_new(["--db", self.db, "--views", self.out], now=T0 + 10, out=lambda s: None), 0)
        lines = []
        self.assertEqual(self.vc.main_new(["--db", self.db, "--views", self.out], now=T0 + 700, out=lines.append), 1)             # older than 600 s
        self.assertTrue(any("FAIL" in x and "release" in x for x in lines), lines)
        p = Path(self.out) / "release.json"
        doc = json.loads(p.read_text())
        self.rows(doc)[3004]["owner"] = "somebody-else"
        p.write_text(json.dumps(doc))
        lines = []
        self.assertEqual(self.vc.main_new(["--db", self.db, "--views", self.out], now=T0 + 10, out=lines.append), 1)
        self.assertTrue(any("FAIL" in x and "3004" in x for x in lines), lines)                                                   # names the row
        self.assertEqual(self.vc.main_new(["--db", self.db + ".missing", "--views", self.out], now=T0 + 10, out=lambda s: None), 1)   # no database: NOT CHECKED, never ok

    def test_side_by_side_of_20_rows_shows_the_same_fields_old_and_new(self):
        new = self.vb.build_release(self.db, now=T0)
        old = old_view(self.truth, T0)
        res = self.vb.side_by_side(old, new, 20)
        self.assertEqual(len(res), 20)
        self.assertEqual([r["id"] for r in res], sorted(self.rows(old))[:20])
        for r in res:
            self.assertEqual(r["differences"], [], r)
            self.assertEqual(sorted(r["old"]), sorted(OLD_FIELDS))
            self.assertEqual(sorted(r["new"]), sorted(OLD_FIELDS))
            self.assertTrue(r["same"])
        self.rows(old)[3000]["owner"] = "changed"
        again = self.vb.side_by_side(old, new, 20)
        self.assertEqual(again[0]["differences"], ["owner"])
        self.assertFalse(again[0]["same"])

    def test_a_panel_line_has_result_head_and_time_and_a_check_with_no_result_is_not_checked(self):
        panel = self.vb.build_panel(self.db, now=T0, required=("Tests passed", "nocards", "Scan"))
        lines = {x["check"]: x for x in panel["tickets"]["3000"]["checks"]}
        self.assertEqual(set(lines["Tests passed"]), {"check", "result", "head", "time"})
        self.assertEqual((lines["Tests passed"]["result"], lines["Tests passed"]["head"]), ("pass", HEAD))     # the newest run of the head wins
        self.assertRegex(lines["Tests passed"]["time"], r"^\d{4}-\d\d-\d\d.*\+04:00$")                       # Dubai time
        two = {x["check"]: x["result"] for x in panel["tickets"]["3002"]["checks"]}
        self.assertEqual(two["nocards"], "not checked")                                                      # an event with no result
        self.assertEqual(two["Scan"], "not checked")                                                         # a required check that never ran
        self.assertNotIn("pass", (two["nocards"], two["Scan"]))

    def test_the_builder_writes_no_board_status_or_release_and_never_touches_the_ledger_or_the_network(self):
        before = hashlib.sha256(Path(self.db).read_bytes()).hexdigest()
        self.vb.build_all(self.db, self.out)
        self.assertEqual(sorted(os.listdir(self.out)), ["panel.json", "release.json"])                      # temp files are renamed away
        self.assertEqual(hashlib.sha256(Path(self.db).read_bytes()).hexdigest(), before)
        for r in self.rows(json.loads((Path(self.out) / "release.json").read_text())).values():
            self.assertIsNone(r["status"])                                                                    # the board Status is the mirror's field, not the view's
            self.assertFalse(r["in_project"])
        imported = set()
        for f in ("views_build.py",):
            for node in ast.walk(ast.parse((ENGINE / "tower" / f).read_text())):
                if isinstance(node, ast.Import):
                    imported |= {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom):
                    imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported & {"urllib", "http", "socket", "subprocess", "requests", "ssl"}, set())
        self.assertIn("board Status", self.vb.__doc__)
        self.assertIn("LIMIT", self.vb.__doc__)


if __name__ == "__main__":
    unittest.main()
