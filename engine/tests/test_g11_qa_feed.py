"""Row 1904 (follow-up to rows 1891 and 1889): bifrost/qa_feed.py and `tools/qa_tick.py --gh-facts DIR`. The QA tick is fed `need`, the by-eye OKs and the read line from the KV row, the git diff of the head and the
PR facts file of gh_facts_collect. Fake KV, a fake git diff and a fake file reader only: nothing real is opened, no GitHub, no sqlite."""
import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, qa_feed, qa_order, read_record  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import qa_tick as cli  # noqa: E402

H, B = "a" * 40, "b" * 40
H8 = H[:8]
DIR = "/gh"
AT = "2026-11-30T01:00:00+00:00"
NOW = 1_800_000_000
READ_AT = 1_799_990_000
CM_AT = "2026-12-01T10:00:00Z"
BODY = "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n\n## Five items\nSize: %s\nSplit: one piece\nRisk: %s\nTest cases:\n1. a | test: t1\n"
DIFF = {
    "quoted": '3\t1\t"web/caf\\303\\251.html"\n',
    "accent": "3\t1\tweb/caf\u00e9.html\0","web/page.html": "6\t4\tweb/page.html\n", "tools/x.py": "6\t4\ttools/x.py\n"}


def lines3(head=H, ticket="1"):
    return [{"check": c, "ticket": ticket, "head": head, "result": "pass", "run_id": 1, "finished_at": AT} for c in ("test_honesty", "scope", "ci")]


def row(**kw):
    r = {"row": 1, "stage": 3, "sub_state": "qa", "qa_assignee": "hawkeye", "stage_numbering": 2, "pr": 12, "owner": "Owner-x", "gh_state": {"head_sha": H},
         "read_record": {"sha8": H8, "head": H, "verdict": "APPROVE", "by": "Reader-x", "commenter": "shared", "at": READ_AT}}
    r.update(kw)
    return r


def need_all(read=False, by_eye=False):
    return {"test_honesty": True, "scope": True, "ci": True, "read": read, "by_eye": by_eye}


def facts(size="S", risk="none", head=H, need=None, extra=None, drop=()):
    f = {"start": {"repo": "/r", "head": head, "base": B, "verdict_heads": [], "facts_verdict": False},
         "named": {"body": BODY % (size, risk), "added": ["tests/test_p3_x.py::test_one"]},
         "reads": {"head": head, "need": need or need_all(), "reads": [], "oks": [], "author": "x"},
         "order": {"head": head, "need": need or need_all(), "lines": lines3(head) + list(extra or [])},
         "apply": {"head": head, "need": need or need_all(), "lines": lines3(head) + list(extra or [])}}
    for d in drop:
        f.pop(d, None)
    return f


def cm(body, cid=501, at=CM_AT):
    return {"id": cid, "user": {"login": "shared"}, "body": body, "created_at": at}


def okline(name="Looker-x", head8=H8, pr=12):
    return "BYEYE %s %s OK (%s, widths 1400 900)" % (pr, head8, name)


def ghfile(byeyes=None, **kw):
    inner = {"ticket": "1", "pr": 12, "head_sha": H, "head8": H8, "pr_author": "Builder", "byeyes": [cm(okline())] if byeyes is None else byeyes, "not_checked": []}
    inner.update(kw)
    return {"1": inner}


class Env:
    """The two injected readers: files = {path: object}, diff = {path in the repo: numstat text} or an exception."""
    def __init__(self, files=None, diff="web/page.html"):
        self.files = {os.path.join(DIR, "1-%s.json" % H8): ghfile()} if files is None else files
        self.diff, self.opened, self.diffs = diff, [], []

    def load(self, path):
        self.opened.append(path)
        v = self.files[path]
        if isinstance(v, Exception):
            raise v
        return copy.deepcopy(v)

    def numstat(self, repo, base, head):
        self.diffs.append((repo, base, head))
        if isinstance(self.diff, Exception):
            raise self.diff
        return DIFF[self.diff]

    def merge_base(self, repo, head):
        return B      # the base of the diff is derived (git merge-base origin/main head), never read from the facts file (row 1904)


def feed(f=None, r=None, env=None, ticket="1"):
    env = env or Env()
    return qa_feed.feed_one(ticket, r or row(), f or facts(), DIR, env.numstat, env.load, env.merge_base), env


def plan_of(rows, f, env, apply=False, state=None, kvl=None):
    k = kvl or fk.kvl(rows)
    code, rep, _ = cli.run_kv(k, f, apply=apply, state=state, now=NOW, gh_dir=DIR, numstat=env.numstat, load=env.load, merge_base=env.merge_base)
    return code, rep, k


class Need(unittest.TestCase):
    def test_need_comes_from_the_body_the_diff_and_the_extra_files(self):
        self.assertEqual(qa_feed.parse_numstat("6\t4\tweb/page.html\n-\t-\timg/a.png\n1\t0\tx.py\n"), (11, ["web/page.html", "img/a.png", "x.py"]))      # added plus deleted; a binary file 0 lines, path kept
        (f, nc, ref, notes), _ = feed(r=row())
        self.assertEqual((f["order"]["need"]["read"], f["order"]["need"]["by_eye"]), (True, True))              # Size S, Risk none, but the diff touches web/page.html
        (f, nc, ref, notes), _ = feed(env=Env(diff="tools/x.py"))
        self.assertEqual((f["order"]["need"]["read"], f["order"]["need"]["by_eye"]), (False, False))
        scope = {"check": "scope", "ticket": "1", "head": H, "result": "pass", "run_id": 2, "finished_at": AT, "extra_files": ["a.py"]}
        (f, nc, ref, notes), _ = feed(f=facts(extra=[scope]), env=Env(diff="tools/x.py"))
        self.assertEqual((f["order"]["need"]["read"], f["order"]["need"]["by_eye"]), (True, False))            # an extra file of the head makes the read required
        (f, nc, ref, notes), _ = feed(f=facts(size="S", risk="data"), env=Env(diff="tools/x.py"))
        self.assertEqual(f["reads"]["need"]["read"], True)                                                    # the declared risk is kept

    def test_the_facts_file_can_raise_a_check_and_never_lower_it(self):
        for made_diff, file_need, want in (("tools/x.py", need_all(read=True), (True, False)), ("web/page.html", need_all(), (True, True)), ("tools/x.py", need_all(by_eye=True), (False, True))):
            (f, nc, ref, notes), _ = feed(f=facts(need=file_need), env=Env(diff=made_diff))
            for step in ("reads", "order", "apply"):
                self.assertEqual((f[step]["need"]["read"], f[step]["need"]["by_eye"]), want, (made_diff, step))
            self.assertTrue(all(f["order"]["need"][c] is True for c in ("test_honesty", "scope", "ci")))
            self.assertEqual(f["reads"]["need"], f["order"]["need"])
            self.assertEqual(f["order"]["need"], f["apply"]["need"])
        low = need_all()
        low["ci"] = False                                                                                       # a file that lowers a blocking check is not followed
        (f, nc, ref, notes), _ = feed(f=facts(need=low), env=Env(diff="tools/x.py"))
        self.assertTrue(f["order"]["need"]["ci"])

    def test_a_need_that_cannot_be_made_runs_no_read_order_or_apply(self):
        server = {"check": "server", "ticket": "1", "head": H, "result": "fail", "run_id": 9, "finished_at": AT}
        bad = {
            "no named.body": (lambda f: f["named"].pop("body"), row(), None),
            "two sizes": (lambda f: f["named"].update(body=BODY % ("S", "none") + "Size: M\n"), row(), None),
            "size not in the list": (lambda f: f["named"].update(body=BODY % ("XL", "none")), row(), None),
            "risk not in the list": (lambda f: f["named"].update(body=BODY % ("S", "tiny")), row(), None),
            "no start.repo": (lambda f: f["start"].pop("repo"), row(), None),
            "row head not 40 hex": (lambda f: None, row(gh_state={"head_sha": "abc"}), None),
            "start.head differs": (lambda f: f["start"].update(head=B), row(), None),
            "order names another head": (lambda f: f["order"].update(head=B), row(), None),
            "apply names another head": (lambda f: f["apply"].update(head=B), row(), None),
            "git diff fails": (lambda f: None, row(), RuntimeError("boom")),
        }
        for name, (edit, r, diff_err) in bad.items():
            f = facts(extra=[server])
            edit(f)
            env = Env(diff=diff_err or "tools/x.py")
            code, rep, k = plan_of({"1": r, "2": row(row=2)}, {"1": f}, env)
            self.assertEqual(k.bucket.updates, [], name)
            self.assertEqual(code, 2, name)
            self.assertEqual([x for x in rep["plan"]["reads"] + rep["plan"]["order"] + rep["plan"]["apply"] if x.get("ticket") == "1"], [], name)
            self.assertTrue(any(isinstance(n, str) and n.startswith("NOT CHECKED: ticket 1: need not made: ") for n in rep["not_checked"]), (name, rep["not_checked"]))
        f = facts()
        (nf, nc, ref, notes), _ = feed(f=f, env=Env(diff="tools/x.py"))                                         # the ticket that can be made still is
        self.assertEqual(sorted(k for k in nf), ["apply", "named", "order", "reads", "start"])


class QuotedPaths(unittest.TestCase):
    """Done-check 1904 at 055df378: git quotes a non-ASCII path ("web/caf\\303\\251.html"), so the risk list was empty and --apply passed a UI change unread."""
    def test_a_quoted_path_is_not_readable_and_the_need_is_not_made(self):
        with self.assertRaises(ValueError):
            qa_feed.parse_numstat('3\t1\t"web/caf\\303\\251.html"\n')
        env = Env(diff="quoted")
        (f, nc, ref, notes), _ = feed(env=env)
        self.assertTrue(any("need not made" in n for n in nc), nc)
        for step in ("reads", "order", "apply"):
            self.assertNotIn(step, f)

    def test_the_null_separated_form_keeps_the_path_as_it_is(self):
        self.assertEqual(qa_feed.parse_numstat("3\t1\tweb/caf\u00e9.html\0-\t-\timg/a.png\0"), (4, ["web/caf\u00e9.html", "img/a.png"]))
        self.assertEqual(qa_feed.parse_numstat(""), (0, []))
        (f, nc, ref, notes), _ = feed(env=Env(diff="accent"))
        self.assertEqual((f["order"]["need"]["read"], f["order"]["need"]["by_eye"]), (True, True))      # web/café.html is visible UI: read and by-eye are needed

    def test_a_path_that_starts_with_a_double_quote_is_a_real_path_in_the_null_separated_form(self):
        # git -z never quotes: a file really named "x.html (starts with a quote) is a UI path, not an unreadable one
        self.assertEqual(qa_feed.parse_numstat('2\t1\t"x.html\0'), (3, ['"x.html']))
        self.assertEqual(qa_feed.parse_numstat('1\t0\ta.py\0-\t-\t"img.png\0'), (1, ["a.py", '"img.png']))
        with self.assertRaises(ValueError):                                    # the one-record-per-line form still refuses a quoted path
            qa_feed.parse_numstat('2\t1\t"x.html"\n')

    def test_the_real_git_call_asks_for_z_and_a_real_diff_of_an_accented_ui_file_is_read_as_ui(self):
        import subprocess
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)

        def g(*a):
            return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t"] + list(a), capture_output=True, text=True, check=True).stdout.strip()
        g("init", "-q")
        open(os.path.join(d, "a.txt"), "w").write("x\n")
        g("add", "."), g("commit", "-q", "-m", "a")
        base = g("rev-parse", "HEAD")
        os.makedirs(os.path.join(d, "web"))
        open(os.path.join(d, "web", "caf\u00e9.html"), "w").write("<p>x</p>\n")
        g("add", "."), g("commit", "-q", "-m", "b")
        head = g("rev-parse", "HEAD")
        text = cli.git_numstat(d, base, head)
        self.assertIn("\0", text)
        self.assertEqual(qa_feed.parse_numstat(text), (1, ["web/caf\u00e9.html"]))
        need = qa_feed.qa.computed(*qa_feed.parse_numstat(text))
        self.assertTrue(need["risk"], need)                                         # the path is seen as UI: the risk list is not empty


class Lines(unittest.TestCase):
    def need_both(self, **kw):
        return dict(rows={"1": row(**kw)}, f={"1": facts()}, env=Env())

    def test_only_the_facts_file_of_the_row_head_and_pr_is_used(self):
        path = os.path.join(DIR, "1-%s.json" % H8)
        other = lambda **kw: {path: ghfile(**kw)}      # noqa: E731
        cases = {"missing": {}, "unreadable": {path: ValueError("x")}, "other ticket": {path: {"2": ghfile()["1"]}},
                 "other full head": other(head_sha=H8 + "b" * 32), "other PR": other(pr=99)}
        for name, files in cases.items():
            env = Env(files=files)
            code, rep, k = plan_of({"1": row()}, {"1": facts()}, env)
            self.assertEqual((code, k.bucket.updates), (2, []), name)
            self.assertEqual(rep["plan"]["reads"] + rep["plan"]["order"] + rep["plan"]["apply"], [], name)
            self.assertTrue(any("no readable facts file for PR 12 head %s" % H8 in str(n) for n in rep["not_checked"]), (name, rep["not_checked"]))
        env = Env(files={path: ghfile(), os.path.join(DIR, "1-%s.json" % ("c" * 8)): ValueError("never")})
        plan_of({"1": row()}, {"1": facts()}, env)
        self.assertEqual(env.opened, [path])                                                                    # a file of another head is never opened
        env = Env(files={}, diff="tools/x.py")
        code, rep, k = plan_of({"1": row()}, {"1": facts()}, env)                                              # nothing needs a read or by-eye: no file is asked for
        self.assertEqual((env.opened, code), ([], 0))

    def test_a_byeye_ok_on_the_head_becomes_the_by_eye_line_in_the_dry_plan(self):
        env = Env()
        code, rep, k = plan_of({"1": row()}, {"1": facts()}, env)
        cid = 501
        want = {"check": "by_eye", "ticket": "1", "head": H, "result": "pass", "run_id": cid, "finished_at": int(read_record.at_value(CM_AT))}
        self.assertEqual((code, k.bucket.updates), (0, []))
        self.assertIn(want, rep["plan"]["reads"][0]["data"])
        self.assertIn(want, rep["plan"]["order"][0]["data"]["lines"])
        self.assertIn(want, rep["plan"]["apply"][0]["order"]["lines"])
        (f, nc, ref, notes), _ = feed()
        self.assertIn(want, f["apply"]["lines"])
        self.assertEqual(len(rep["plan"]["order"][0]["data"]["lines"]), 5)                                      # 3 script lines, the read line and the by-eye line

    def test_an_ok_that_must_not_count_leaves_by_eye_owed(self):
        def case(byeyes=None, r=None, **kw):
            env = Env(files={os.path.join(DIR, "1-%s.json" % H8): ghfile(byeyes=byeyes, **kw)})
            (f, nc, ref, notes), _ = feed(r=r or row(), env=env)
            return f, nc, ref, notes
        refused = {"author": dict(byeyes=[cm(okline("Builder"))]), "owner": dict(byeyes=[cm(okline("Owner-x"))]), "bot": dict(byeyes=[cm(okline("dume"))])}
        for name, kw in refused.items():
            f, nc, ref, notes = case(**kw)
            self.assertEqual(qa_order.build_order("1", H, f["order"]["need"], f["order"]["lines"])["owed"], ["by_eye"], name)
            self.assertEqual((len(ref), nc), (1, []), name)
            self.assertIn("REFUSED", ref[0], name)
            self.assertFalse([x for x in f["order"]["lines"] if x["check"] == "by_eye"], name)
        for name, kw in {"another head": dict(byeyes=[cm(okline(head8="d" * 8))]), "widths 1400 only": dict(byeyes=[cm("BYEYE 12 %s OK (Looker-x, widths 1400)" % H8)])}.items():
            f, nc, ref, notes = case(**kw)
            self.assertEqual(qa_order.build_order("1", H, f["order"]["need"], f["order"]["lines"])["owed"], ["by_eye"], name)
            self.assertEqual((nc, ref), ([], []), name)
            self.assertFalse([n for n in notes if "REFUSED" in n or "NOT CHECKED" in n], name)
        for name, (kw, r) in {"owner empty": ({}, row(owner="")), "byeyes not checked": (dict(byeyes="not checked"), row())}.items():
            f, nc, ref, notes = case(r=r, **kw)
            self.assertEqual(qa_order.build_order("1", H, f["order"]["need"], f["order"]["lines"])["owed"], ["by_eye"], name)
            self.assertTrue(len(nc) == 1 and nc[0].startswith("NOT CHECKED: ticket 1: "), (name, nc))
            self.assertEqual(ref, [], name)
        # exit codes: a refused OK is exit 1, a NOT CHECKED anywhere is exit 2 and wins; the refused note stays in the report
        env = Env(files={os.path.join(DIR, "1-%s.json" % H8): ghfile(byeyes=[cm(okline("Builder"))])})
        code, rep, k = plan_of({"1": row()}, {"1": facts()}, env)
        self.assertEqual((code, len(rep["refused"]), rep["not_checked"], k.bucket.updates), (1, 1, [], []))
        code, rep, k = plan_of({"1": row(), "2": row(row=2, pr=13)}, {"1": facts(), "2": facts()}, env)
        self.assertEqual((code, len(rep["refused"]) >= 1), (2, True))

    def test_an_unread_author_gives_no_line_and_no_pass(self):
        env = Env(files={os.path.join(DIR, "1-%s.json" % H8): ghfile(pr_author="not checked")})
        code, rep, k = plan_of({"1": row()}, {"1": facts()}, env)
        self.assertEqual((code, k.bucket.updates), (2, []))
        self.assertEqual(rep["plan"]["reads"], [])
        self.assertTrue(any(isinstance(n, dict) and n["step"] == "reads" for n in rep["not_checked"]), rep["not_checked"])
        (f, nc, ref, notes), _ = feed(env=env)
        self.assertIsNone(f["reads"]["author"])
        self.assertFalse([x for x in f["order"]["lines"] if x["check"] in ("read", "by_eye")])

    def test_the_read_line_comes_from_the_read_record(self):
        (f, nc, ref, notes), _ = feed()
        rl = [x for x in f["order"]["lines"] if x["check"] == "read"]
        self.assertEqual(rl, [{"check": "read", "ticket": "1", "head": H, "result": "pass", "run_id": "rr:%s:%d" % (H8, READ_AT), "finished_at": READ_AT}])
        self.assertEqual(qa_order.build_order("1", H, f["order"]["need"], f["order"]["lines"])["result"], "ready")
        (f, nc, ref, notes), _ = feed(r=row(read_record=None))
        o = qa_order.build_order("1", H, f["order"]["need"], f["order"]["lines"])
        self.assertEqual((o["owed"], o["result"]), (["read"], "waiting"))

    def test_hand_made_read_and_by_eye_lines_are_dropped(self):
        hand = [{"check": c, "ticket": "1", "head": H, "result": "pass", "run_id": 7, "finished_at": AT} for c in ("read", "by_eye")]
        env = Env(files={os.path.join(DIR, "1-%s.json" % H8): ghfile(byeyes=[])})
        (f, nc, ref, notes), _ = feed(f=facts(need=need_all(True, True), extra=hand), r=row(read_record=None), env=env)
        for step in ("order", "apply"):
            self.assertEqual([x["check"] for x in f[step]["lines"]], ["test_honesty", "scope", "ci"], step)       # every other line is kept, unchanged
            self.assertEqual(f[step]["lines"], lines3())
        self.assertEqual(qa_order.build_order("1", H, f["apply"]["need"], f["apply"]["lines"])["owed"], ["read", "by_eye"])
        drops = [n for n in notes if "line of the facts file dropped: made from the PR comment or the read record only" in n]
        self.assertEqual(sorted(drops), ["ticket 1: by_eye line of the facts file dropped: made from the PR comment or the read record only",
                                         "ticket 1: read line of the facts file dropped: made from the PR comment or the read record only"])


class Cli(unittest.TestCase):
    def test_apply_stores_the_by_eye_line_once_and_dry_writes_nothing(self):
        env = Env()
        k = fk.kvl({"1": row()})
        code, rep, _ = cli.run_kv(k, {"1": facts()}, apply=False, now=NOW, gh_dir=DIR, numstat=env.numstat, load=env.load, merge_base=env.merge_base)
        self.assertEqual((code, k.bucket.updates), (0, []))
        state = {"apply_done": []}
        code, rep, _ = cli.run_kv(k, {"1": facts()}, apply=True, state=state, now=NOW, gh_dir=DIR, numstat=env.numstat, load=env.load, merge_base=env.merge_base)
        self.assertEqual(code, 0, rep.get("not_checked"))
        r = k.bucket.row("1")
        by = [x for x in r["qa"][H8] if x["check"] == "by_eye"]
        self.assertEqual(by, [{"check": "by_eye", "head": H, "result": "pass", "run_id": 501, "finished_at": int(read_record.at_value(CM_AT))}])
        self.assertEqual(kv_ledger.row_engine_stage(r, "1")[0], 4)
        self.assertEqual(r["qa_events"][-1]["type"], "QA_PASSED")
        puts = len(k.bucket.updates)
        self.assertEqual(puts, 1)
        code, rep, _ = cli.run_kv(k, {"1": facts()}, apply=True, state=state, now=NOW, gh_dir=DIR, numstat=env.numstat, load=env.load, merge_base=env.merge_base)
        self.assertEqual(len(k.bucket.updates), puts)                                                          # the second run writes nothing

    def test_without_gh_facts_the_facts_file_is_used_as_it_is(self):
        env = Env()
        k = fk.kvl({"1": row()})
        code, rep, _ = cli.run_kv(k, {"1": facts()}, now=NOW, numstat=env.numstat, load=env.load)
        self.assertEqual((env.opened, env.diffs), ([], []))
        self.assertEqual(rep["plan"]["order"][0]["data"]["lines"], lines3())

    def test_the_flag_is_in_the_cli(self):
        import io
        import contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--help"])
        self.assertIn("--gh-facts", out.getvalue())


class TheJsxLimitIsGone(unittest.TestCase):
    """Row 1906 AP5: qa.UI counts jsx now, so the old LIMIT line of qa_feed ('.jsx is not visible UI') must be gone, and no line of the docstring says it."""
    def test_the_docstring_no_longer_says_jsx_is_not_visible_ui(self):
        doc = qa_feed.__doc__
        self.assertNotIn(".jsx` is not visible UI", doc)
        self.assertNotIn("a separate row adds it", doc)
        self.assertIn("a fresh reader looked at widths 1400 and 900", doc)      # the other LIMIT line stays
        self.assertTrue(doc.rstrip().endswith("not checked here."))


if __name__ == "__main__":
    unittest.main()
