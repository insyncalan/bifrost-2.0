"""Row 2010 (N7c, G11): bifrost/byeye_run.py (part A of the by-eye runner seam; tools/byeye_tick.py is part B). Fake KV, fake git readers, temp folders only:
nothing real is started (no model, no reader, no KV, no GitHub, no wo.py, no crontab, no browser, no real clock)."""
import copy
import json
import os
import unittest

from bifrost import byeye_run, read_record

B = "e" * 40
DIR = "/gh"
NOW = 1_800_000_000
CM_AT = "2026-12-01T10:00:00Z"
AT = "2026-11-30T01:00:00+00:00"
BODY = "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n\n## Five items\nSize: S\nSplit: one piece\nRisk: none\nTest cases:\n1. a | test: t1\n"
DIFF = {"/web": "6\t4\tweb/page.html\n", "/tools": "6\t4\ttools/x.py\n"}


def head_of(n):
    return "abcd"[n - 1] * 40


def row(n, **kw):
    r = {"row": n, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "pr": 10 + n, "owner": "Owner-x", "gh_state": {"head_sha": head_of(n)}}
    r.update(kw)
    return r


def lines3(head, ticket):
    return [{"check": c, "ticket": ticket, "head": head, "result": "pass", "run_id": 1, "finished_at": AT} for c in ("test_honesty", "scope", "ci")]


def facts(n, repo="/web"):
    h, t = head_of(n), str(n)
    return {"start": {"repo": repo, "head": h, "base": B, "verdict_heads": [], "facts_verdict": False}, "named": {"body": BODY, "added": ["t"]},
            "order": {"head": h, "need": {}, "lines": lines3(h, t)}, "apply": {"head": h, "need": {}, "lines": lines3(h, t)}}


def cm(body, cid=501):
    return {"id": cid, "user": {"login": "shared"}, "body": body, "created_at": CM_AT}


def okline(n, name="Looker-x"):
    return "BYEYE %d %s OK (%s, widths 1400 900)" % (10 + n, head_of(n)[:8], name)


def ghfile(n, byeyes=None, **kw):
    inner = {"ticket": str(n), "pr": 10 + n, "head_sha": head_of(n), "head8": head_of(n)[:8], "pr_author": "Builder", "byeyes": [] if byeyes is None else byeyes, "not_checked": []}
    inner.update(kw)
    return {str(n): inner}


def gh_path(n, d=DIR):
    return os.path.join(d, "%d-%s.json" % (n, head_of(n)[:8]))


class Env:
    """The injected readers of qa_feed: files = {path: object or Exception}."""
    def __init__(self, files, diffs=None):
        self.files, self.diffs, self.opened = files, diffs or DIFF, []

    def load(self, path):
        self.opened.append(path)
        v = self.files[path]
        if isinstance(v, Exception):
            raise v
        return copy.deepcopy(v)

    def numstat(self, repo, base, head):
        return self.diffs[repo]

    def merge_base(self, repo, head):
        return B


def orders_of(rows, fcts, env):
    return byeye_run.orders(rows, fcts, DIR, env.numstat, env.load, env.merge_base)


def one_env():
    return Env({gh_path(1): ghfile(1)}), {"1": row(1)}, {"1": facts(1)}


class Orders(unittest.TestCase):
    def test_only_a_ticket_that_needs_a_by_eye_and_has_no_ok_gets_an_order(self):
        files = {gh_path(1): ghfile(1), gh_path(2): ghfile(2), gh_path(3): ghfile(3, byeyes=[cm(okline(3))])}      # 4 has no facts file
        env = Env(files)
        rows = {str(n): row(n) for n in (1, 2, 3, 4)}
        fcts = {"1": facts(1), "2": facts(2, repo="/tools"), "3": facts(3), "4": facts(4)}
        orders, nc, notes = orders_of(rows, fcts, env)
        self.assertEqual([o["ticket"] for o in orders], ["1"])          # 2 needs no by-eye, 3 has an ok on this head
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 4: "), nc)
        self.assertEqual(env.opened, [gh_path(1), gh_path(3), gh_path(4)])        # the file of 2 is never asked for: no need, no file
        rows["1"]["stage"], rows["1"]["sub_state"] = 2, "building"      # a ticket outside stage 3 has no order
        orders, nc, notes = orders_of(rows, fcts, env)
        self.assertEqual(orders, [])
        self.assertTrue(all(not isinstance(x, dict) for x in orders))
        other = {gh_path(1): ghfile(1, byeyes=[cm("BYEYE 11 %s OK (Looker-x, widths 1400 900)" % ("f" * 8))])}      # an ok on another head does not count
        orders, nc, notes = orders_of({"1": row(1)}, {"1": facts(1)}, Env(other))
        self.assertEqual([o["ticket"] for o in orders], ["1"])
        refused = {gh_path(1): ghfile(1, byeyes=[cm(okline(1, "Builder"))])}      # an ok by the author does not count: still owed
        orders, nc, notes = orders_of({"1": row(1)}, {"1": facts(1)}, Env(refused))
        self.assertEqual(len(orders), 1)
        self.assertTrue(any("REFUSED" in n for n in notes), notes)

    def test_the_order_has_exactly_the_documented_keys(self):
        env, rows, fcts = one_env()
        orders, nc, notes = orders_of(rows, fcts, env)
        o = orders[0]
        want = {"ticket": "1", "pr": 11, "head": head_of(1), "head8": head_of(1)[:8], "widths": [1400, 900], "not_readers": ["Builder", "Owner-x"],
                "line_form": "BYEYE 11 %s OK (<Name>, widths 1400 900)" % head_of(1)[:8]}
        self.assertEqual(o, want)
        self.assertEqual(sorted(o), sorted(["ticket", "pr", "head", "head8", "widths", "not_readers", "line_form"]))
        self.assertEqual(json.loads(json.dumps(o)), o)
        self.assertNotIn("/", json.dumps(o).replace(head_of(1), ""))      # no path of the tower


class Take(unittest.TestCase):
    def test_answer_is_checked_with_the_byeye_rules_before_a_line_is_made(self):
        env, rows, fcts = one_env()
        o = orders_of(rows, fcts, env)[0][0]
        got = byeye_run.take(o, {"reader": "Looker-x", "ok": True, "note": "fine"}, NOW)
        line = "BYEYE 11 %s OK (Looker-x, widths 1400 900)" % head_of(1)[:8]
        self.assertEqual((got["kind"], got["line"]), ("line", line))
        p = read_record.parse_byeye_line(got["line"])
        self.assertEqual((p["pr"], p["sha8"], p["by"]), ("11", head_of(1)[:8], "Looker-x"))
        refused = ["Builder", "Owner-x", "dume", "nobody", "has space", "Lооker-x"]      # author, owner, relay login, word for nobody, not login-shaped, two scripts
        for name in refused:
            r = byeye_run.take(o, {"reader": name, "ok": True, "note": ""}, NOW)
            self.assertEqual((r["kind"], r["line"]), ("refused", None), name)
            self.assertTrue(r["msg"], name)
        r = byeye_run.take(o, {"reader": "Looker-x", "ok": False, "note": "the header is cut"}, NOW)
        self.assertEqual((r["kind"], r["line"]), ("no_ok", None))
        self.assertIn("the header is cut", r["msg"])
        for bad in ({"reader": "Looker-x", "ok": "true"}, {"reader": "Looker-x", "ok": 1}, {"reader": 5, "ok": True}, {"ok": True}, [], "x", None):
            r = byeye_run.take(o, bad, NOW)
            self.assertEqual((r["kind"], r["line"]), ("not_checked", None), bad)
