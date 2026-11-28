"""P10 done contract (docs/implementation-plan.md, "P10 Board and panel views unchanged"): the release view and the panel are built from the read side of the new ledger,
views_check.py runs on that source and exits 0, and a side-by-side of 20 rows shows the same fields as the old view. One test per done box, plus the panel line, the ten panel sections and the no-board-write rule.
LIMIT: the old source on the tower is not reachable from tests, so "same as today" is shown against a fixture of the old view shape taken from facts_build.py, not against live data.
There is no old-to-new stage mapping (the ledger is rebuilt): stage-valued fields are listed apart as "values differ by design", every other field is compared by value."""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

T0 = 1_795_000_000
HEAD = "a" * 40
OLD_HEAD = "b" * 40
VIEWS_CHECK = ENGINE / "tower" / "views_check.py"
SECTIONS = {"why_this_stage", "time_in_stage", "next_action", "pr", "ci", "merge_state", "read_on_head", "board_status", "gates", "history"}
STAND_IN = os.path.expanduser("~/ag/handover/p10-snap2/release.json")
BY_DESIGN = "values differ by design (stages renumbered, ledger rebuilt)"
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
            self.assertEqual(r["differences"], [], r)                                       # ruling 27-11 02:11: src names its source (old "PR n open", new the event_log): by design, not a failure
            self.assertEqual(r["by_design"]["src"]["new"], "event_log")
            self.assertEqual(sorted(r["old"]), sorted(OLD_FIELDS))
            self.assertEqual(sorted(r["new"]), sorted(OLD_FIELDS))
            self.assertTrue(r["same"])
            self.assertIn("stage", r["by_design"])                                          # renumbered by design: listed apart, not a difference
        self.assertEqual([r["new"]["stage"] for r in res][:2], [3, 0])                       # the new stage, as the ledger holds it (no mapping from the old)
        self.rows(old)[3000]["owner"] = "changed"
        again = self.vb.side_by_side(old, new, 20)
        self.assertEqual(again[0]["differences"], ["owner"])
        self.assertFalse(again[0]["same"])

    def test_a_panel_line_has_result_head_and_time_and_a_check_with_no_result_is_not_checked(self):
        panel = self.vb.build_panel(self.db, now=T0, required=("Tests passed", "nocards", "Scan"))
        lines = {x["check"]: x for x in panel["tickets"]["3000"]["sections"]["ci"]}
        self.assertEqual(set(lines["Tests passed"]), {"check", "result", "head", "time"})
        self.assertEqual((lines["Tests passed"]["result"], lines["Tests passed"]["head"]), ("pass", HEAD))     # the newest run of the head wins
        self.assertRegex(lines["Tests passed"]["time"], r"^\d{4}-\d\d-\d\d.*\+04:00$")                       # Dubai time
        two = {x["check"]: x["result"] for x in panel["tickets"]["3002"]["sections"]["ci"]}
        self.assertEqual(two["nocards"], "not checked")                                                      # an event with no result
        self.assertEqual(two["Scan"], "not checked")                                                         # a required check that never ran
        self.assertNotIn("pass", (two["nocards"], two["Scan"]))

    def test_the_panel_of_a_ticket_has_the_ten_sections_and_the_stage_names_come_from_the_rules_file(self):
        panel = self.vb.build_panel(self.db, now=T0, required=("Tests passed", "nocards"))
        t, bare = panel["tickets"]["3000"], panel["tickets"]["3001"]
        self.assertEqual(set(t["sections"]), SECTIONS)
        self.assertEqual(set(bare["sections"]), SECTIONS)
        self.assertEqual(t["stage_name"], "3 QA")                                                    # the name is the rules file's
        self.assertEqual(t["sections"]["why_this_stage"]["event"], "PR_OPENED")                      # the last recorded move into the stage
        from bifrost import dume
        tis = t["sections"]["time_in_stage"]
        self.assertGreater(tis["seconds"], 0)
        self.assertEqual(tis["since"], dume.dubai(T0 - tis["seconds"]))                              # seconds and the Dubai time since, from the same moment
        self.assertIn("QA_PASSED", [x["event"] for x in t["sections"]["next_action"]])               # allowed from state 3 by the rules file
        self.assertEqual(t["sections"]["pr"]["number"], 4000)
        self.assertEqual({x["check"]: x["result"] for x in t["sections"]["gates"]}, {"Tests passed": "pass", "nocards": "not checked"})
        self.assertEqual(t["sections"]["read_on_head"], "not checked")
        self.assertEqual(t["sections"]["board_status"], "not checked")                               # the ledger records no mirror write: never guessed, never written here
        self.assertEqual([(h["from"], h["to"]) for h in t["sections"]["history"]], [("(none)", "0 Backlog"), ("0 Backlog", "3 QA")])
        for name in SECTIONS:                                                                        # a section without data reads "not checked" and says why in one line
            for tk in (t, bare):
                if tk["sections"][name] == "not checked":
                    self.assertRegex(tk["reasons"][name], r"^[^\n]{8,}$", (tk["ticket"], name))
                else:
                    self.assertNotIn(name, tk["reasons"])
        self.assertEqual(bare["sections"]["pr"], "not checked")
        self.assertEqual(bare["sections"]["ci"], "not checked")
        rules = json.loads((ENGINE.parent / "rules" / "transitions.json").read_text())
        rules["states"]["3"] = "3 Quality gate"
        tmp = Path(self.tmp.name) / "rules.json"
        tmp.write_text(json.dumps(rules))
        with mock.patch.dict(os.environ, {"BIFROST_TRANSITIONS": str(tmp)}):
            other = self.vb.build_panel(self.db, now=T0)
            rel = self.vb.build_release(self.db, now=T0)
        self.assertEqual(other["tickets"]["3000"]["stage_name"], "3 Quality gate")
        self.assertEqual(other["tickets"]["3000"]["sections"]["history"][-1]["to"], "3 Quality gate")
        self.assertEqual(rel["phases"][3], "3 Quality gate")
        self.assertEqual(self.vb.build_panel(self.db, now=T0, rules=str(tmp))["tickets"]["3000"]["stage_name"], "3 Quality gate")   # or as a parameter

    def test_side_by_side_lists_stage_fields_in_the_by_design_group_and_does_not_fail_on_them(self):
        new = self.vb.build_release(self.db, now=T0)
        old = old_view(self.truth, T0)
        res = self.vb.side_by_side(old, new, 20)
        for r in res:
            self.assertEqual(sorted(r["by_design"]), sorted(k for k in ("stage", "gh_stage", "src") if r["old"][k] != r["new"][k]))
            self.assertTrue(set(r["by_design"]).isdisjoint(r["differences"]))                    # a stage-valued field is never counted as a difference
        self.assertEqual(res[0]["by_design"]["stage"], {"old": 4, "new": 3})                         # both values shown, no mapping
        old_f = self.rows(old)[3001]
        old_f["closed"] = True                                                                        # any other field: compared by value
        self.assertIn("closed", self.vb.side_by_side(old, new, 20)[1]["differences"])
        path = Path(self.tmp.name) / "old.json"
        path.write_text(json.dumps(old))
        p = subprocess.run([sys.executable, str(ENGINE / "tower" / "views_build.py"), "--db", self.db, "--out", self.out, "--side-by-side", str(path)], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(BY_DESIGN, p.stdout)
        self.assertEqual(self.vb.BY_DESIGN, BY_DESIGN)


    def test_an_out_folder_that_does_not_exist_yet_is_made(self):
        """Found in the live run of 27-11: --out naming a folder not yet there crashed with FileNotFoundError."""
        out = os.path.join(self.out, "not", "there", "yet")
        p = subprocess.run([sys.executable, str(ENGINE / "tower" / "views_build.py"), "--db", self.db, "--out", out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted(os.listdir(out)), ["panel.json", "release.json"])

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

    # ---- K3: D2, D4, D5, D8 as runnable commands (done.json names the -k patterns below) ----
    def old_view_from_facts_build(self):
        """The old view made the way the tower makes it: facts_build.derive() on ledger rows, with its two helper modules stubbed (they live on the tower, not in this repo)."""
        import types
        import facts_build
        led, cmds = types.ModuleType("ledger"), types.ModuleType("ledger_cmds")
        led.open_pr_rows = lambda shaped: [(int(p["title"]), p["number"]) for p in shaped]
        cmds.match_tag = lambda rel, tags: None
        L, prs = {}, []
        for r in self.truth:
            g = {"issue_state": "open", "title_full": r["title"]}
            if r["pr"]:
                g["pr"] = r["pr"]
                prs.append({"number": r["pr"], "title": str(r["id"])})
            L[r["id"]] = {"gh_state": g, "title": r["title"], "owner": r["owner"], "release": r["release"], "stage": r["stage"] + 1}
        with mock.patch.dict(sys.modules, {"ledger": led, "ledger_cmds": cmds}):
            return dict(at=T0, rels=facts_build.derive(L, {}, {"open": prs}, {}, T0))

    def sbs(self, *args):
        return subprocess.run([sys.executable, str(ENGINE / "tower" / "views_sidebyside.py"), *args], capture_output=True, text=True, timeout=60)

    def test_side_by_side_of_20_rows_command_prints_20_lines_and_fails_on_a_difference_outside_the_by_design_fields(self):
        old, new = self.old_view_from_facts_build(), self.vb.build_release(self.db, now=T0)
        po, pn = Path(self.tmp.name) / "old.json", Path(self.tmp.name) / "new.json"
        po.write_text(json.dumps(old))
        pn.write_text(json.dumps(new))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "20")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len([x for x in p.stdout.splitlines() if x.endswith(" same") or " same " in x]), 20, p.stdout)
        self.assertIn(BY_DESIGN, p.stdout)
        self.rows(old)[3003]["owner"] = "changed"
        po.write_text(json.dumps(old))
        p = self.sbs("--old", str(po), "--new", str(pn))
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"3003\s+DIFF\s+owner")

    def test_the_builder_writes_no_board_field_and_touches_the_ledger_not_even_with_every_outside_call_made_to_raise(self):
        """Hash of the ledger file before and after a run on a COPY; the gateway, subprocess and the network raise if reached."""
        import shutil
        import socket
        import urllib.request
        from bifrost import dume
        copy = os.path.join(self.tmp.name, "copy.db")
        shutil.copy(self.db, copy)
        before = hashlib.sha256(Path(copy).read_bytes()).hexdigest()

        def boom(*a, **k):
            raise AssertionError("outside call from the builder")
        with mock.patch.object(dume, "Gateway", boom), mock.patch.object(subprocess, "run", boom), mock.patch.object(subprocess, "Popen", boom), \
                mock.patch.object(socket.socket, "connect", boom), mock.patch.object(urllib.request, "urlopen", boom):
            self.vb.build_all(copy, self.out)
        self.assertEqual(hashlib.sha256(Path(copy).read_bytes()).hexdigest(), before)
        # (a read-only open of a WAL ledger can leave -shm/-wal beside it: not a ledger write, the file hash above is the same as before the run)
        for r in self.rows(json.loads((Path(self.out) / "release.json").read_text())).values():
            self.assertIsNone(r["status"])
            self.assertFalse(r["in_project"])

    def test_side_by_side_of_20_rows_against_a_release_json_given_as_a_path_and_not_checked_when_it_is_missing(self):
        """D5: the old file is an argument. The real tower file (~/wo/web/data/release.json) is NOT CHECKED here; the stand-in is the p10-snap2 copy."""
        p = self.sbs("--old", os.path.join(self.tmp.name, "missing.json"), "--new", os.path.join(self.tmp.name, "missing.json"))
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("not checked", p.stdout.lower())
        self.assertEqual(self.sbs().returncode, 2)                                                           # no arguments: usage, not a pass

    def test_side_by_side_is_not_checked_when_fewer_rows_were_compared_than_asked_and_never_same_on_zero_rows(self):
        """Read of #103: 0 rows compared printed 'same' and exited 0. Fewer rows than asked, or none, is exit 2 'not checked'."""
        new = self.vb.build_release(self.db, now=T0)
        po, pn = Path(self.tmp.name) / "empty.json", Path(self.tmp.name) / "full.json"
        pn.write_text(json.dumps(new))
        po.write_text(json.dumps({"rels": {k: [] for k in new["rels"]}}))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "20")
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("not checked", p.stdout.lower())
        self.assertIn("0 of 20", p.stdout)
        keep = sorted(self.rows(new))[:3]
        po.write_text(json.dumps({"rels": {k: [r for r in v if r["id"] in keep] for k, v in new["rels"].items()}}))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "20")
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("3 of 20", p.stdout)
        self.assertEqual(self.sbs("--old", str(po), "--new", str(pn), "--rows", "3").returncode, 0)     # asking for what exists is fine

    def two_files(self, keep=None):
        """old.json and new.json (the new view built from the fixture ledger); the old one holds only the ids in keep when given."""
        new = self.vb.build_release(self.db, now=T0)
        po, pn = Path(self.tmp.name) / "o.json", Path(self.tmp.name) / "n.json"
        pn.write_text(json.dumps(new))
        po.write_text(json.dumps({"rels": {k: [r for r in v if keep is None or r["id"] in keep] for k, v in new["rels"].items()}}))
        return po, pn, new

    def test_side_by_side_refuses_rows_below_1_the_same_file_twice_and_a_flag_without_a_value(self):
        """Survivors of the read of #103: each is exit 2 'not checked', never 0 and never 1."""
        po, pn, new = self.two_files()
        for args in (("--rows", "0"), ("--rows", "-3"), ("--rows", "x"), ("--rows",)):
            p = self.sbs("--old", str(po), "--new", str(pn), *args)
            self.assertEqual(p.returncode, 2, (args, p.stdout))
            self.assertIn("not checked", p.stdout.lower(), args)
        p = self.sbs("--old", str(pn), "--new", str(pn), "--rows", "3")
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("same file", p.stdout)
        for args in (("--old", str(po), "--new", str(pn.with_name("gone.json"))), ("--old", str(po.with_name("gone.json")), "--new", str(pn)), ("--old", str(po), "--new")):
            p = self.sbs(*args)
            self.assertEqual(p.returncode, 2, (args, p.stdout))
            self.assertIn("not checked", p.stdout.lower(), args)

    def test_side_by_side_without_rows_asks_for_20_and_prints_each_row_the_by_design_values_and_the_count(self):
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        po, pn, new = self.two_files(keep)
        p = self.sbs("--old", str(po), "--new", str(pn))
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("3 of 20", p.stdout)                                                      # no --rows means 20
        old = json.loads(po.read_text())
        row = self.rows(old)[keep[0]]
        row["stage"] = row["stage"] + 1
        row["gh_stage"] = 4
        po.write_text(json.dumps(old))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
        self.assertEqual(p.returncode, 0, p.stdout)
        lines = p.stdout.splitlines()
        self.assertEqual(len([x for x in lines if x.rstrip().endswith(" same")]), 3, p.stdout)
        self.assertIn("%-8s stage old %s new %s" % (keep[0], row["stage"], self.rows(new)[keep[0]]["stage"]), lines)
        self.assertIn("%-8s gh_stage old 4 new %s" % (keep[0], self.rows(new)[keep[0]]["gh_stage"]), lines)
        self.assertEqual(lines[-1], "3 rows compared, 0 with a difference")
        self.rows(old)[keep[1]]["owner"] = "changed"
        po.write_text(json.dumps(old))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (1, "3 rows compared, 1 with a difference"))

    def test_side_by_side_is_not_checked_when_a_compared_row_lacks_the_core_fields_on_either_side(self):
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        for side in ("old", "new"):
            po, pn, new = self.two_files(keep)
            doc = json.loads((po if side == "old" else pn).read_text())
            row = self.rows(doc)[keep[1]]
            for k in ("owner", "stage"):
                del row[k]
            (po if side == "old" else pn).write_text(json.dumps(doc))
            p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
            self.assertEqual(p.returncode, 2, (side, p.stdout))
            self.assertIn("not checked", p.stdout.lower())
            self.assertIn("%s row %s lacks stage, owner" % (side, keep[1]), p.stdout)

    def test_side_by_side_flag_followed_by_a_flag_whole_rows_and_the_n_minus_1_boundary_are_exit_2(self):
        """Read of #103: a flag followed by a flag, --rows 3.0, and both files one row short of --rows are 'not checked', never 0 or 1."""
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        po, pn, new = self.two_files(keep)
        pn.write_text(json.dumps({"rels": {k: [r for r in v if r["id"] in keep] for k, v in new["rels"].items()}}))
        for args in (("--old", "--new", str(pn)), ("--old", str(po), "--new", "--rows", "3"), ("--old", str(po), "--new", str(pn), "--rows", "--old")):
            p = self.sbs(*args)
            self.assertEqual(p.returncode, 2, (args, p.stdout))
            self.assertIn("has no value", p.stdout, args)
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3.0")
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("whole number", p.stdout)
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "4")                        # both files hold 3 rows (n-1) and 4 are asked
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("3 of 4 rows compared", p.stdout)
        self.assertEqual(self.sbs("--old", str(po), "--new", str(pn), "--rows", "3").returncode, 0)

    def test_side_by_side_the_same_file_by_a_symlink_or_a_dotdot_path_is_refused(self):
        po, pn, new = self.two_files()
        link = Path(self.tmp.name) / "link.json"
        link.symlink_to(pn)
        sub = Path(self.tmp.name) / "sub"
        sub.mkdir()
        for other in (str(link), str(sub / ".." / pn.name)):
            p = self.sbs("--old", str(pn), "--new", other, "--rows", "3")
            self.assertEqual(p.returncode, 2, (other, p.stdout))
            self.assertIn("same file", p.stdout)

    def test_side_by_side_each_core_field_missing_on_either_side_is_not_checked_one_case_each(self):
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        for field in ("id", "title", "pr", "release"):
            for side in ("old", "new"):
                po, pn, new = self.two_files(keep)
                target = po if side == "old" else pn
                doc = json.loads(target.read_text())
                for v in doc["rels"].values():
                    for r in v:
                        if r.get("id") == keep[1]:
                            r.pop(field, None)
                            r["_marker"] = 1
                target.write_text(json.dumps(doc))
                p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
                self.assertEqual(p.returncode, 2, (field, side, p.stdout, p.stderr))
                self.assertNotIn("Traceback", p.stdout + p.stderr, (field, side))
                self.assertIn("not checked", p.stdout.lower(), (field, side))

    def test_side_by_side_a_comparison_that_raises_is_exit_2_not_1_and_an_unreadable_file_is_named(self):
        po, pn, new = self.two_files()
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text(json.dumps({"rels": 5}))                                                # parses, but the comparison cannot run on it
        p = self.sbs("--old", str(bad), "--new", str(pn), "--rows", "3")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("cannot compare", p.stdout)
        self.assertNotIn("Traceback", p.stdout + p.stderr)
        junk = Path(self.tmp.name) / "junk.json"
        junk.write_text("{not json")
        for flag, args in (("--old", ("--old", str(junk), "--new", str(pn))), ("--new", ("--old", str(po), "--new", str(junk)))):
            p = self.sbs(*args, "--rows", "3")
            self.assertEqual(p.returncode, 2, p.stdout)
            self.assertIn("cannot read %s %s" % (flag, junk), p.stdout)

    def test_side_by_side_only_one_of_old_and_new_given_is_exit_2_with_the_usage_and_no_traceback(self):
        """Survivor of the read of #103 (845a7308): 'not old_p or not new_p' made an 'and' crashed in realpath(None) and no test saw it."""
        po, pn, new = self.two_files()
        for args in (("--old", str(po)), ("--new", str(pn)), ("--old", str(po), "--rows", "3")):
            p = self.sbs(*args)
            self.assertEqual(p.returncode, 2, (args, p.stdout, p.stderr))
            self.assertIn("usage", p.stdout.lower(), args)
            self.assertNotIn("Traceback", p.stdout + p.stderr, args)

    def test_side_by_side_a_row_that_only_the_old_view_holds_is_a_difference_exit_1_never_a_crash(self):
        """Survivor of the read of #103: 'r[side] is not None' made 'True' and no test had a row on ONE side only."""
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        po, pn, new = self.two_files(keep)
        doc = json.loads(pn.read_text())
        for k, v in doc["rels"].items():
            doc["rels"][k] = [r for r in v if r["id"] != keep[1]]
        pn.write_text(json.dumps(doc))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
        self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stdout + p.stderr)
        self.assertRegex(p.stdout, r"%s\s+DIFF\s+id" % keep[1])
        self.assertIn("3 rows compared, 1 with a difference", p.stdout)

    def test_side_by_side_several_differing_fields_are_listed_on_one_line_joined_by_comma_space(self):
        """Kills: ', '.join(r["differences"]) -> ' '.join (views_sidebyside.py:64)."""
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        po, pn, new = self.two_files(keep)
        old = json.loads(po.read_text())
        row = self.rows(old)[keep[0]]
        row["owner"], row["title"] = "x-owner", "x-title"
        po.write_text(json.dumps(old))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"%s\s+DIFF\s+owner, title\n" % keep[0])                      # sorted by field name, ", " between

    def test_side_by_side_a_row_without_src_is_still_compared_src_is_not_a_core_field(self):
        """Kills: CORE = (..., "release", "src") (views_sidebyside.py:13). Contract: CORE is title stage owner pr release only; src is a by-design field and may be absent on a side."""
        keep = sorted(self.rows(self.vb.build_release(self.db, now=T0)))[:3]
        po, pn, new = self.two_files(keep)
        old = json.loads(po.read_text())
        self.rows(old)[keep[1]].pop("src")
        po.write_text(json.dumps(old))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "3")
        self.assertEqual(p.returncode, 1, p.stdout)                                              # 1 (src lacks on one side = a difference), NOT 2 "not checked"
        self.assertRegex(p.stdout, r"%s\s+DIFF\s+src" % keep[1])
        self.assertNotIn("lacks", p.stdout)

    def test_side_by_side_rows_1_is_accepted_and_0_is_refused(self):
        """Read of #103 (55f20789): 'n < 1' became 'n < 2' and 'n <= 1' and nothing asked for exactly 1 row."""
        po, pn, new = self.two_files()
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("1 rows compared", p.stdout)
        self.assertEqual(self.sbs("--old", str(po), "--new", str(pn), "--rows", "0").returncode, 2)

    def test_side_by_side_not_checked_names_at_most_the_first_five_rows_that_lack_a_core_field_in_row_order(self):
        """Survivor of the read of #103: 'lacking[:5]' became '[:1]' and no test saw the cap or the order."""
        ids = sorted(self.rows(self.vb.build_release(self.db, now=T0)))
        self.assertGreaterEqual(len(ids), 7)
        keep = ids[:7]
        po, pn, new = self.two_files(keep)
        doc = json.loads(po.read_text())
        for v in doc["rels"].values():
            for r in v:
                r.pop("owner", None)
        po.write_text(json.dumps(doc))
        p = self.sbs("--old", str(po), "--new", str(pn), "--rows", "7")
        self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
        said = [i for i in keep if "old row %s lacks owner" % i in p.stdout]
        self.assertEqual(said, keep[:5], p.stdout)
        self.assertEqual(p.stdout.count(" lacks "), 5, p.stdout)
        self.assertIn("; ".join("old row %s lacks owner" % i for i in keep[:5]), p.stdout)               # the entries are joined with "; " (not ", ")

    @unittest.skipUnless(os.path.exists(STAND_IN), "stand-in %s absent (too large for a fixture, 152 KB; the real tower file is not on this box)" % STAND_IN)
    def test_side_by_side_of_20_rows_runs_on_the_stand_in_release_json_of_real_size(self):
        copy = os.path.join(self.tmp.name, "stand-in-copy.json")                                 # the same file as --old and --new is refused (compares nothing): a copy proves only that it parses
        shutil.copy(STAND_IN, copy)
        p = self.sbs("--old", STAND_IN, "--new", copy, "--rows", "20")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(len([x for x in p.stdout.splitlines() if " same" in x]), 20, p.stdout)

    def test_the_views_build_command_line_parses_and_exits_2_with_not_checked_when_the_ledger_path_is_missing(self):
        """D8: the runbook command (docs/p10-views/d8-runbook.md). Running it on the tower is a live run and is NOT built here."""
        out = os.path.join(self.tmp.name, "nope")
        p = subprocess.run([sys.executable, str(ENGINE / "tower" / "views_build.py"), "--db", os.path.join(self.tmp.name, "missing.db"), "--out", out], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("not checked", p.stdout.lower())
        self.assertFalse(os.path.exists(out))
        self.assertEqual(subprocess.run([sys.executable, str(ENGINE / "tower" / "views_build.py")], capture_output=True, text=True, timeout=60).returncode, 2)     # usage
        rb = (ENGINE.parent / "docs" / "p10-views" / "d8-runbook.md").read_text()
        self.assertIn("views_build.py --db", rb)
        self.assertIn("not checked", rb.lower())


class D2D4Harden(Case):
    """Tests added after a mutation sweep of the code that D2, D3 and D4 run: each pins a value a mutant of views_build, views_sidebyside or views_check left unchanged."""

    def led(self, evs, name="s.db"):
        """A small ledger through the gateway. evs: dicts with ticket, kind and optional body, stage, head, result, run_id, finished_ts, source, ts."""
        from bifrost import dume
        path = os.path.join(self.tmp.name, name)
        gw = dume.Gateway(path, now=lambda: T0, backup=False, catch_up=False)
        seqs = {}
        for n, e in enumerate(evs):
            e = dict(e)
            t, kind, body = e.pop("ticket"), e.pop("kind"), e.pop("body", {})
            seqs[t] = seqs.get(t, 0) + 1
            env = {"ticket": t, "seq": seqs[t], "source": e.pop("source", "engine"), "source_id": f"{t}-{seqs[t]}", "event": dict({"kind": kind}, **body), "actor": "dume-bot", "role": "Engine",
                   "ts": e.pop("ts", T0 - 50_000 + n * 10)}
            env.update(e)
            r = gw.append({k: v for k, v in env.items() if v is not None})
            assert r["status"] == "accepted", r
        gw.close()
        return path

    def test_release_row_closed_tagged_title_cut_and_gh_stage_come_from_the_stage_and_the_github_events(self):
        db = self.led([
            {"ticket": "4000", "kind": "TICKET_CREATED", "stage": 4, "body": {"title": "t" * 150}},
            {"ticket": "4001", "kind": "TICKET_CREATED", "stage": 5},
            {"ticket": "4002", "kind": "TICKET_CREATED", "stage": 6},
            {"ticket": "4003", "kind": "TICKET_CREATED", "stage": 7},
            {"ticket": "4004", "kind": "TICKET_CREATED", "stage": 1},
            {"ticket": "4004", "kind": "PR_OPENED", "stage": 2, "source": "github"},
            {"ticket": "4004", "kind": "PR_OPENED", "stage": 3, "source": "github"},
            {"ticket": "4004", "kind": "TICKET_CREATED", "stage": 4}])
        rows = self.rows(self.vb.build_release(db, now=T0))
        self.assertEqual([rows[i]["closed"] for i in (4000, 4001, 4002, 4003)], [False, True, True, True])
        self.assertEqual([rows[i]["tagged"] for i in (4000, 4001, 4002, 4003)], [False, False, True, False])      # 7 = Reverted after release is not tagged
        self.assertEqual(rows[4000]["title"], "t" * 140)
        self.assertEqual(rows[4004]["gh_stage"], 3)                                                              # the newest github event; the engine event at 4 does not count
        self.assertIsNone(rows[4000]["gh_stage"])

    def test_release_gh_stage_is_the_github_stage_and_none_for_a_row_with_only_engine_events(self):
        rows = self.rows(self.vb.build_release(self.db, now=T0))
        self.assertEqual([rows[3000 + i]["gh_stage"] for i in range(4)], [3, None, 3, None])

    def test_the_views_carry_the_dubai_clock_and_are_written_world_readable(self):
        rel, pan = self.vb.build_all(self.db, self.out, now=T0)
        self.assertEqual((rel["asOf"], pan["asOf"]), ("15:06 Dubai", "15:06 Dubai"))
        for f in ("release.json", "panel.json"):
            self.assertEqual(os.stat(os.path.join(self.out, f)).st_mode & 0o777, 0o644)

    def test_line_of_names_the_release_line_and_none_for_no_release(self):
        self.assertEqual([self.vb.line_of(x) for x in ("1.2.0", "v1.3.4", "", None, "x")], ["1.2", "1.3", "none", "none", "none"])
        db = self.led([{"ticket": "4100", "kind": "TICKET_CREATED", "stage": 0, "body": {"title": "no release"}}])
        self.assertEqual(list(self.vb.build_release(db, now=T0)["rels"]), ["none"])

    def test_the_panel_ci_lists_only_checks_on_the_current_head_newest_finish_first_then_run_id_and_keeps_read_apart(self):
        old, fin = "c" * 40, T0 - 1000
        db = self.led([
            {"ticket": "5000", "kind": "TICKET_CREATED", "stage": 0},
            {"ticket": "5000", "kind": "PR_OPENED", "stage": 3, "head": old, "body": {"pr": 7}},
            {"ticket": "5000", "kind": "CI_RESULT", "head": old, "result": "pass", "body": {"check": "OldHeadOnly"}},
            {"ticket": "5000", "kind": "PR_OPENED", "head": HEAD, "body": {"pr": 7}},
            {"ticket": "5000", "kind": "CI_RESULT", "head": HEAD, "result": "pass", "run_id": "1", "finished_ts": fin, "body": {"check": "Tests passed"}},
            {"ticket": "5000", "kind": "CI_RESULT", "head": HEAD, "result": "fail", "run_id": "1", "finished_ts": T0 - 2000, "body": {"check": "Tests passed"}},      # later event, earlier finish: loses
            {"ticket": "5000", "kind": "CI_RESULT", "head": HEAD, "result": "pass", "run_id": "2", "finished_ts": T0 - 500, "body": {"check": "Scan"}},
            {"ticket": "5000", "kind": "CI_RESULT", "head": HEAD, "result": "fail", "run_id": "1", "finished_ts": T0 - 500, "body": {"check": "Scan"}},                # same finish, lower run id, later event: loses
            {"ticket": "5000", "kind": "CI_RESULT", "head": HEAD, "result": "pass", "finished_ts": T0 - 100, "body": {"check": "read"}}])
        from bifrost import dume
        sec = self.vb.build_panel(db, now=T0)["tickets"]["5000"]["sections"]
        self.assertEqual([(x["check"], x["result"], x["head"]) for x in sec["ci"]], [("Scan", "pass", HEAD), ("Tests passed", "pass", HEAD)])
        self.assertEqual(sec["ci"][1]["time"], dume.dubai(fin))
        self.assertEqual((sec["read_on_head"]["check"], sec["read_on_head"]["result"], sec["read_on_head"]["time"]), ("READ", "pass", dume.dubai(T0 - 100)))

    def test_a_required_read_that_never_ran_is_not_checked_in_read_on_head_and_in_the_gates_never_a_pass(self):
        db = self.led([
            {"ticket": "5001", "kind": "TICKET_CREATED", "stage": 0},
            {"ticket": "5001", "kind": "PR_OPENED", "stage": 3, "head": HEAD, "body": {"pr": 8}},
            {"ticket": "5001", "kind": "CI_RESULT", "head": HEAD, "result": "pass", "body": {"check": "Tests passed"}}])
        t = self.vb.build_panel(db, now=T0, required=("READ",))["tickets"]["5001"]
        self.assertEqual(t["sections"]["read_on_head"], "not checked")
        self.assertEqual(t["reasons"]["read_on_head"], "no READ result recorded on head aaaaaaaa")
        self.assertEqual(t["sections"]["gates"], [{"check": "READ", "result": "not checked", "head": HEAD, "time": None}])
        self.assertEqual([x["check"] for x in t["sections"]["ci"]], ["Tests passed"])

    def test_a_risk_event_adds_read_and_by_eye_to_the_required_gates(self):
        db = self.led([
            {"ticket": "5002", "kind": "TICKET_CREATED", "stage": 0},
            {"ticket": "5002", "kind": "PR_OPENED", "stage": 3, "head": HEAD, "body": {"pr": 9}},
            {"ticket": "5002", "kind": "RISK_RAISED"}])
        g = self.vb.build_panel(db, now=T0, required=("Tests passed",))["tickets"]["5002"]["sections"]["gates"]
        self.assertEqual([(x["check"], x["result"]) for x in g], [("Tests passed", "not checked"), ("READ", "not checked"), ("BY_EYE", "not checked")])
        g = self.vb.build_panel(db, now=T0, required=("read",))["tickets"]["5002"]["sections"]["gates"]
        self.assertEqual([x["check"] for x in g], ["READ", "BY_EYE"])                                          # a gate already named is not added twice

    def test_time_in_stage_is_never_negative_and_history_keeps_the_last_20_moves(self):
        evs = [{"ticket": "5003", "kind": "TICKET_CREATED", "stage": 1}] + [{"ticket": "5003", "kind": "PR_OPENED", "stage": 2 - n % 2} for n in range(24)]
        db = self.led(evs)
        t = self.vb.build_panel(db, now=T0 - 200_000)["tickets"]["5003"]["sections"]
        self.assertEqual(t["time_in_stage"]["seconds"], 0)
        h = self.vb.build_panel(db, now=T0)["tickets"]["5003"]["sections"]["history"]
        self.assertEqual([m["seq"] for m in h], list(range(6, 26)))

    def test_merge_state_is_the_newest_merge_event_and_board_status_the_mirror_record_with_the_newest_time(self):
        db = self.led([
            {"ticket": "5004", "kind": "TICKET_CREATED", "stage": 0},
            {"ticket": "5004", "kind": "MERGE_QUEUED"},
            {"ticket": "5004", "kind": "MERGED"},
            {"ticket": "5004", "kind": "BOARD_MIRRORED", "source": "github", "body": {"field": "status", "value": "In QA", "written_ts": T0 - 300}},
            {"ticket": "5004", "kind": "BOARD_MIRRORED", "source": "github", "body": {"field": "release", "value": "1.2.0", "written_ts": T0 - 100}}])
        from bifrost import dume
        s = self.vb.build_panel(db, now=T0)["tickets"]["5004"]["sections"]
        self.assertEqual((s["merge_state"]["event"], s["merge_state"]["seq"]), ("MERGED", 3))
        self.assertEqual(s["board_status"], {"status": "In QA", "release": "1.2.0", "time": dume.dubai(T0 - 100), "source": "github"})

    def test_views_build_command_prints_the_number_of_rows_written_and_the_usage_line_exactly(self):
        out = os.path.join(self.tmp.name, "cmd")
        p = subprocess.run([sys.executable, str(ENGINE / "tower" / "views_build.py"), "--db", self.db, "--out", out], capture_output=True, text=True, timeout=60)
        self.assertEqual((p.returncode, p.stdout), (0, "views_build: 22 rows written to %s\n" % out))
        p = subprocess.run([sys.executable, str(ENGINE / "tower" / "views_build.py")], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.stdout, "usage: views_build.py --db LEDGER.db --out DIR [--required a,b] [--side-by-side OLD_release.json [--rows N]]\n")

    # ---- views_check (the new source) ----
    def check(self, now, views=None):
        lines = []
        rc = self.vc.main_new(["--db", self.db, "--views", views or self.out], now=now, out=lines.append)
        return rc, lines

    def test_views_check_a_view_exactly_600_s_old_is_ok_and_601_s_is_a_fail_naming_the_limit(self):
        self.vb.build_all(self.db, self.out, now=T0)
        self.assertEqual(self.check(T0 + 600)[0], 0)
        rc, lines = self.check(T0 + 601)
        self.assertEqual(rc, 1)
        self.assertTrue(any(x.startswith("release") and "FAIL" in x and "age 601 older than 600 s" in x for x in lines), lines)

    def test_views_check_without_db_or_views_prints_the_usage_and_exits_1(self):
        lines = []
        self.assertEqual(self.vc.main_new([], out=lines.append), 1)
        self.assertEqual(lines, ["usage: views_check.py --db LEDGER.db --views DIR"])
        lines = []
        self.assertEqual(self.vc.main_new(["--db", self.db], out=lines.append), 1)
        self.assertEqual(lines, ["usage: views_check.py --db LEDGER.db --views DIR"])

    def test_views_check_on_a_ledger_without_a_ticket_is_not_checked_never_a_pass(self):
        self.db = self.led([])
        self.vb.build_all(self.db, self.out, now=T0)
        rc, lines = self.check(T0 + 5)
        self.assertEqual(rc, 1)
        self.assertTrue(any(x.startswith("ledger_tickets") and "NOT_CHECKED" in x for x in lines), lines)

    def test_views_check_names_at_most_8_differing_rows_and_counts_them_all(self):
        self.vb.build_all(self.db, self.out, now=T0)
        p = Path(self.out) / "release.json"
        doc = json.loads(p.read_text())
        for i in range(3000, 3009):
            self.rows(doc)[i]["owner"] = "x"
        p.write_text(json.dumps(doc))
        rc, lines = self.check(T0 + 5)
        self.assertEqual(rc, 1)
        line = [x for x in lines if x.startswith("release_vs_ledger")][0]
        self.assertIn("rows that differ: 9 %s" % [str(i) for i in range(3000, 3008)], line)

    def test_views_check_fails_when_the_panel_differs_from_the_ledger_and_names_the_ticket(self):
        self.vb.build_all(self.db, self.out, now=T0)
        p = Path(self.out) / "panel.json"
        doc = json.loads(p.read_text())
        doc["tickets"]["3004"]["stage"] = 1
        p.write_text(json.dumps(doc))
        rc, lines = self.check(T0 + 5)
        self.assertEqual(rc, 1)
        self.assertTrue(any(x.startswith("panel_vs_ledger") and "FAIL" in x and "tickets that differ: 1 ['3004']" in x for x in lines), lines)

    def test_views_check_an_unreadable_panel_file_is_a_fail_missing_or_unreadable(self):
        self.vb.build_all(self.db, self.out, now=T0)
        (Path(self.out) / "panel.json").write_text("not json")
        rc, lines = self.check(T0 + 5)
        self.assertEqual(rc, 1)
        self.assertTrue(any(x.startswith("panel ") and "FAIL" in x and "missing or unreadable" in x for x in lines), lines)

    def test_views_check_builds_the_panel_with_the_gates_the_panel_file_was_built_with(self):
        self.vb.build_all(self.db, self.out, now=T0, required=("Tests passed", "nocards"))
        rc, lines = self.check(T0 + 5)
        self.assertEqual(rc, 0, lines)

    def test_views_check_a_ledger_that_cannot_be_read_is_one_vs_ledger_not_checked_line(self):
        self.vb.build_all(self.db, self.out, now=T0)
        lines = []
        rc = self.vc.main_new(["--db", self.db + ".missing", "--views", self.out], now=T0 + 5, out=lines.append)
        self.assertEqual(rc, 1)
        self.assertEqual(len([x for x in lines if x.startswith("vs_ledger") and "NOT_CHECKED" in x]), 1, lines)

    def test_view_age_uses_the_file_time_when_the_at_is_not_an_epoch_and_never_goes_below_0(self):
        p = Path(self.out) / "v.json"
        p.write_text("{}")
        m = os.path.getmtime(p)
        self.assertEqual(self.vc.view_age(str(p), {"at": 5}, m + 7), 7)
        self.assertEqual(self.vc.view_age(str(p), {"at": m + 1000}, m), 0)
        self.assertEqual(self.vc.view_age(str(p), {}, m - 50), 0)
        self.assertIsNone(self.vc.view_age(str(p) + ".gone", {}, m))


if __name__ == "__main__":
    unittest.main()
