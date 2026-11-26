"""Box 8.3 [W]: reports to the Human cover release 1.3 only, open and not delivered (existing ruling).
The ruling's words: docs/bifrost-stage-review-rules-design-23-11.md section 3, the Report row: 'quarter-hour report and the morning report, release 1.3 only, open and not delivered'.
Built: readapi.in_human_scope (release 1.3 or 1.3.x as ledger.py:324 tests it, not closed, not delivered as core.mjs:318 says it), readapi.human_report and /api/human_report?since=&now=:
the lines of /api/report (scheduler.report_lines) whose row is in that scope now. /api/report itself is unchanged (3.7: every scheduler event has its line).
LIMIT: the tower's quarter-hour and morning reports are not in this repo; that they read /api/human_report is NOT CHECKED here."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import XE, XT, H1  # noqa: E402

H = 3600
ROWS = {"R13": "1.3", "R137": "1.3.7", "R14": "1.4", "RNONE": None, "R130": "1.30", "R113": "11.3", "RCLOSED": "1.3", "RNOT": "none"}
MERGED = {"RDELIV": "1.3.9", "RMERGED": "1.3.9"}                          # stage 6 at the sweep; RDELIV is then delivered (Released, tag check passed)


def _put(con, name, t, n0=0):
    for i, (by, ev, ts) in enumerate(t.log[n0:], n0):
        r = ledger.submit(con, {"ticket": name, "event": ev, "signed_by": by, "order_ref": f"{name}-{i}", "ts": ts}, XE)
        assert r["status"] == "accepted", (name, ev, r)


def build(path):
    con = db.migrate(db.connect(path))
    for name, rel in {**ROWS, **MERGED}.items():
        t = XT(3 if name in ROWS else 7)
        if rel is not None:
            t.do("Head", {"kind": "RELEASE_SET", "release": rel, "by": "w"})
        _put(con, name, t)
    since = max(json.loads(r[0])["context"]["stage_since"] for r in con.execute("SELECT snapshot FROM tickets"))
    scheduler.run_once(con, since + 13 * H, XE)                            # a super alert on every row (stages 3 and 6: 12 h)
    late = since + 14 * H
    r = ledger.submit(con, {"ticket": "RCLOSED", "event": {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "Head", "reason": "dropped"}, "signed_by": "Head", "order_ref": "c1", "ts": late}, XE)
    assert r["status"] == "accepted", r
    for i, (by, ev) in enumerate((("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}),
                                  ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True}))):
        r = ledger.submit(con, {"ticket": "RDELIV", "event": ev, "signed_by": by, "order_ref": f"d{i}", "ts": late + i + 1}, XE)
        assert r["status"] == "accepted", (ev, r)
    return con


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")), "h.db")
        build(cls.path).close()
        cls.ro = readapi.open_readonly(cls.path)

    def test_the_fixture_is_what_it_says(self):
        st = {t: readapi.state(self.ro, t) for t in [*ROWS, *MERGED]}
        self.assertEqual({t: s.get("release") for t, s in st.items()}, {**ROWS, **MERGED})
        self.assertEqual({t: s["stage"] for t, s in st.items()}, {**{t: 3 for t in ROWS}, "RDELIV": 7, "RMERGED": 6})
        self.assertTrue(st["RCLOSED"]["closed"])
        self.assertTrue(st["RDELIV"]["tag"]["verified"] is True and not st["RDELIV"]["closed"])     # delivered, still open (GitHub not seen closed)
        every = {x["ticket"] for x in readapi.report(self.ro)}
        self.assertEqual(every, {*ROWS, *MERGED})                           # every row has a line in /api/report: the scope is what leaves lines out

    def test_the_human_report_holds_release_1_3_open_not_delivered_only(self):
        got = readapi.human_report(self.ro)
        self.assertEqual({x["ticket"] for x in got["lines"]}, {"R13", "R137", "RMERGED"})
        everything = readapi.report(self.ro)
        self.assertEqual(got["lines"], [x for x in everything if x["ticket"] in ("R13", "R137", "RMERGED")])     # the same lines, the same order, nothing reworded
        self.assertEqual(got["left_out"], len(everything) - len(got["lines"]))
        self.assertGreater(got["left_out"], 0)
        self.assertEqual(got["scope"], readapi.HUMAN_SCOPE)

    def test_api_report_is_unchanged(self):
        self.assertEqual([(x["seq"], x["ticket"], x["text"]) for x in readapi.route(self.ro, "/api/report")[1]["lines"]], scheduler.report_lines(self.ro))

    def test_the_route_and_its_filters(self):
        st, body = readapi.route(self.ro, "/api/human_report")
        self.assertEqual((st, body["lines"], body["since"]), (200, readapi.human_report(self.ro)["lines"], 0))
        seqs = [x["seq"] for x in body["lines"]]
        st, body = readapi.route(self.ro, "/api/human_report?since=%d" % seqs[0])
        self.assertEqual((st, [x["seq"] for x in body["lines"]], body["since"]), (200, seqs[1:], seqs[0]))
        for path in ("/api/human_report?since=abc", "/api/human_report?now=x", "/api/human_report?limit=3", "/api/human_report?since=1&since=2", "/api/human_report?release=1.4"):
            self.assertEqual(readapi.route(self.ro, path)[0], 400, path)
        self.assertEqual(readapi.route(self.ro, "/api/human_report/R13")[0], 404)

    def test_over_http(self):
        srv = readapi.make_server(self.path, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/human_report" % srv.server_address[1], timeout=10) as r:
                body = json.loads(r.read())
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual({x["ticket"] for x in body["lines"]}, {"R13", "R137", "RMERGED"})


class Rule(unittest.TestCase):
    """in_human_scope on a row's view, one condition at a time."""
    BASE = {"stage": 3, "release": "1.3", "closed": None, "tag": None, "flags": {}}

    def scope(self, **kw):
        return readapi.in_human_scope(dict(self.BASE, **kw))

    def test_release(self):
        for rel in ("1.3", "1.3.0", "1.3.9", "1.3.12"):
            self.assertTrue(self.scope(release=rel), rel)
        for rel in (None, "", "none", "1.4", "1.30", "11.3", "1.31.2", "2.1.3", " 1.3", 13, ["1.3"]):
            self.assertFalse(self.scope(release=rel), rel)

    def test_open(self):
        self.assertFalse(self.scope(closed={"kind": "shipped"}))
        self.assertFalse(self.scope(closed={"kind": "not_planned"}))
        self.assertTrue(self.scope(closed=None))

    def test_delivered_as_core_mjs_says_it(self):
        done = {"stage": 7, "tag": {"verified": True, "exact": True}}
        self.assertFalse(self.scope(**done))
        self.assertTrue(self.scope(stage=7, tag={"verified": None, "exact": True}))          # tag check not passed: not delivered
        self.assertTrue(self.scope(stage=7, tag={"verified": True, "wrong": True}))           # the wrong tag: not delivered
        self.assertTrue(self.scope(stage=7, tag={"verified": True}, flags={"done_void": "BODY_EDITED at 1"}))      # done-check void: not delivered (2.10)
        self.assertTrue(self.scope(stage=6, tag={"verified": True}))                          # merged, not released: not delivered
        self.assertTrue(self.scope(stage=7, tag=None))

    def test_unknown_row(self):
        self.assertFalse(readapi.in_human_scope(None))


if __name__ == "__main__":
    unittest.main()
