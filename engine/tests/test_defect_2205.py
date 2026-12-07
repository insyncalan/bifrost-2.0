"""Row 2205: file_clash counts only when two rows edit the same lines, key or section of a file. Plain dicts and strings only: no git, no ledger, no live call."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost.entry_check import entry_check, scope_clash  # noqa: E402
from bifrost import entry_facts  # noqa: E402

DOC = "docs/design-v2.0.md"
SWEEP = "engine/rules/sweep.json"
TRANS = "rules/transitions.json"


def facts(files, busy=None, **kw):
    f = {"ticket": "2129", "files": files, "busy": busy if busy is not None else []}
    f.update(kw)
    return f


def other(ticket, files):
    return {"ticket": ticket, "stage": 3, "files": files}


def clash(f):
    r = entry_check(f)
    return [x for x in r["failing"] if x["check"] == "file_clash"], r


class Defect2205(unittest.TestCase):
    def test_disjoint_lines_do_not_clash(self):
        bad, r = clash(facts([DOC + ":10-20"], [other("2128", [DOC + ":30-40"])]))
        self.assertEqual(bad, [])
        bad, _ = clash(facts([DOC + ":10-20"], [other("2128", [DOC + ":21"])]))      # no open PR: the Files-line scopes decide
        self.assertEqual(bad, [])
        bad, _ = clash(facts([DOC + ":10-20"], open_pr_files={"2128": {"pr": 5, "files": [DOC + ":21"]}}))      # open PR: whole-file compare (Romanoff 14:13, hunks are row 2243)
        self.assertEqual(len(bad), 1)
        self.assertIn("hunks NOT CHECKED", bad[0]["why"])
        self.assertIn(DOC, bad[0]["why"])
        bad, _ = clash(facts([DOC + ":10-20"], open_pr_files={"2128": {"pr": 5, "files": [SWEEP]}}))      # another file: no clash
        self.assertEqual(bad, [])
        bad, _ = clash(facts([SWEEP + "::alpha"], [other("2128", [SWEEP + "::beta"])]))
        self.assertEqual(bad, [])
        mine, _w = entry_facts.files_scoped("Files: `%s:10-20`\n" % DOC)      # from the row bodies, the way pickup gathers them
        busy = entry_facts.busy_facts([("2128", 3)], {"2128": "Files: `%s:30-40`\n" % DOC}, "2129")
        bad, _ = clash(facts(mine, busy))
        self.assertEqual(bad, [])

    def test_overlapping_lines_clash_and_the_line_names_them(self):
        bad, r = clash(facts([DOC + ":10-20"], [other("2128", [DOC + ":15-30"])]))
        self.assertEqual(len(bad), 1)
        for s in ("2128", DOC, "15-20"):
            self.assertIn(s, bad[0]["why"])
        self.assertEqual(r["reason"], "clash")
        bad, _ = clash(facts([SWEEP + "::alpha"], [other("2128", [SWEEP + "::alpha"])]))
        self.assertEqual(len(bad), 1)
        self.assertIn("alpha", bad[0]["why"])
        bad, _ = clash(facts([SWEEP + "::alpha.x"], [other("2128", [SWEEP + "::alpha"])]))      # a dotted key inside the other row's key
        self.assertEqual(len(bad), 1)
        bad, _ = clash(facts([DOC + ":5"], [other("2128", [DOC + ":1-5"])]))      # the shared line is the last one
        self.assertEqual(len(bad), 1)

    def test_unreadable_lines_are_a_clash_not_checked(self):
        for mine, theirs in (([DOC + ":"], [DOC + ":1-5"]),                  # no line list after the colon
                             ([DOC + ":1-5"], [DOC + ":9-3"]),              # a bad range on the other row
                             ([DOC + ":1-5"], [DOC + "::"])):               # an empty key
            bad, r = clash(facts(mine, [other("2128", theirs)]))
            self.assertEqual(len(bad), 1, (mine, theirs))
            self.assertIn("not checked", bad[0]["why"].lower())
            self.assertEqual(r["reason"], "clash")
        bad, r = clash(facts([DOC + ":1-5"], [other("2128", [DOC + "::k"])], files_unreadable={DOC: "the file is not at the base"}))
        self.assertEqual(len(bad), 1)
        self.assertIn("not at the base", bad[0]["why"])
        self.assertIn("not checked", bad[0]["why"].lower())
        bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC + ":1-5"])]))      # overlap in a plain case is a plain clash, not an NC
        self.assertNotIn("not checked", bad[0]["why"].lower())

    def test_a_whole_file_row_clashes_with_every_row_on_it(self):
        busy = [other("2128", [DOC + ":1-5"]), other("2130", [DOC + "::k"]), other("2131", [SWEEP])]
        bad, r = clash(facts([DOC], busy))
        self.assertEqual(len(bad), 1)
        self.assertIn("2128", bad[0]["why"])
        self.assertIn("2130", bad[0]["why"])
        self.assertNotIn("2131", bad[0]["why"])
        bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC]), other("2130", [DOC])]))      # and the other way round
        self.assertIn("2128", bad[0]["why"])
        self.assertIn("2130", bad[0]["why"])

    def test_hostile_line_inputs_are_a_clash_never_a_pass(self):
        hostile = ["", None, DOC + ":9-3", DOC + ":-5", DOC + ":99999999999999999999-999999999999999999999", DOC + ":abc", DOC + ":1-5\r\n", DOC + ":1-5\r", 7,
                   DOC + ":1-5:1-5", DOC + ":0-3", DOC + ":" + "9" * 5000, DOC + ":\x00\x1b[31m1-5"]
        for h in hostile:
            for side in (0, 1):
                mine, theirs = ([DOC + ":10-20"], [h]) if side else ([h], [DOC + ":10-20"])
                try:
                    bad, r = clash(facts(mine, [other("2128", theirs)]))
                except Exception as e:      # noqa: BLE001
                    self.fail("crash on %r: %r" % (h, e))
                self.assertEqual(len(bad), 1, h)
                self.assertEqual(r["result"], "fail", h)
                self.assertIn("not checked", bad[0]["why"].lower(), h)
                self.assertNotIn("\x1b", bad[0]["why"])
                self.assertNotIn("\x00", bad[0]["why"])
                self.assertNotIn("\r", bad[0]["why"])
                self.assertLess(len(bad[0]["why"]), 600, h)
        bad, _ = clash(facts([DOC + ":10-20", DOC + ":10-20"], [other("2128", [DOC + ":30-31", DOC + ":30-31"])]))      # duplicate ranges are fine
        self.assertEqual(bad, [])

    def test_the_0643_case_disjoint_keys_do_not_clash(self):
        mine = [DOC + "::stage-1", SWEEP + "::alpha", TRANS + "::T05"]
        theirs = [DOC + "::stage-2", SWEEP + "::beta", TRANS + "::T06"]
        bad, r = clash(facts(mine, [other("2128", theirs)]))
        self.assertEqual(bad, [])
        body = lambda keys: "Files:\n" + "".join("- `%s`\n" % k for k in keys)      # noqa: E731
        busy = entry_facts.busy_facts([("2128", 3)], {"2128": body(theirs)}, "2129")
        bad, r = clash(facts(entry_facts.files_scoped(body(mine))[0], busy))      # the 06:43 shape from the bodies
        self.assertEqual(bad, [])
        bad, r = clash(facts(mine, [other("2128", list(mine))]))
        self.assertEqual(len(bad), 1)
        for p in (DOC, SWEEP, TRANS):
            self.assertIn(p, bad[0]["why"])
        self.assertEqual(r["reason"], "clash")

    def test_the_files_line_ranges_reach_the_facts(self):
        body = "Files: `%s:10-20`, `%s::alpha`, `engine/x.py`\n" % (DOC, SWEEP)
        specs, why = entry_facts.files_scoped(body)
        self.assertIsNone(why)
        self.assertEqual(specs, sorted([DOC + ":10-20", SWEEP + "::alpha", "engine/x.py"]))
        self.assertEqual(entry_facts.files_scoped("Edits `a/b.py` here")[0], ["a/b.py"])      # no scope: the whole file
        busy = entry_facts.busy_facts([("2128", 3)], {"2128": body}, "2129")
        self.assertEqual(busy[0]["files"], sorted([DOC + ":10-20", SWEEP + "::alpha", "engine/x.py"]))


GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@x"]


def sh(*a, cwd):
    return subprocess.run(list(a), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Unreadable2205(unittest.TestCase):
    """Round 2: gather() sets files_unreadable from a read of the file at the base, for line-range and key scopes only. Tmp git repos only."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        w = os.path.join(self.d, "w")
        sh("git", "init", "-q", "-b", "main", w, cwd=self.d)
        os.makedirs(os.path.join(w, "docs"))
        os.makedirs(os.path.join(w, "rules"))
        for name, data in (("docs/three.md", "a\nb\nc\n"), ("rules/ok.json", '{"alpha": 1, "beta": 2}'), ("rules/bad.json", "{not json"),
                           ("rules/deep.json", "[" * 100000 + "]" * 100000), ("rules/list.json", "[1, 2]"), ("docs/big.md", "x\n" * 3000000),
                           ("docs/crlf.md", "a\r\nb\r\nc"), ("docs/empty.md", "")):
            open(os.path.join(w, name), "w").write(data)
        sh("git", "add", ".", cwd=w)
        sh(*GIT, "commit", "-qm", "m", cwd=w)
        sh("git", "update-ref", "refs/remotes/origin/main", "HEAD", cwd=w)
        self.repo = w

    def un(self, specs):
        return entry_facts.unreadable_scopes(self.repo, specs)

    def gather(self, body):
        return entry_facts.gather("2129", "t", self.repo, None, "no db", {"2129": body}, None, None, "no board")

    def test_a_readable_range_or_key_is_not_listed(self):
        self.assertEqual(self.un(["docs/three.md:1-3", "docs/three.md:2", "rules/ok.json::alpha", "docs/crlf.md:1-3"]), {})

    def test_missing_file_range_past_end_and_bad_json_are_unreadable(self):
        got = self.un(["docs/gone.md:1-2", "docs/three.md:4-9", "rules/bad.json::alpha", "rules/gone.json::alpha", "docs/empty.md:1"])
        self.assertEqual(sorted(got), ["docs/empty.md", "docs/gone.md", "docs/three.md", "rules/bad.json", "rules/gone.json"])
        for v in got.values():
            self.assertIsInstance(v, str)
            self.assertLess(len(v), 200)
            self.assertTrue(v.isprintable())

    def test_whole_file_scopes_are_never_read(self):
        calls = []
        orig = entry_facts._show
        entry_facts._show = lambda repo, p: calls.append(p) or orig(repo, p)
        try:
            self.assertEqual(self.un(["docs/gone.md", "rules/bad.json"]), {})
            self.assertEqual(calls, [])
            self.un(["docs/three.md:1-2", "docs/three.md:3", "docs/three.md::k"])
        finally:
            entry_facts._show = orig
        self.assertEqual(calls, ["docs/three.md"])      # one git read per distinct path

    def test_hostile_content_gives_a_reason_not_a_traceback(self):
        got = self.un(["rules/deep.json::a", "docs/big.md:1-2", "rules/list.json::a", "docs/x\x00y.md:1-2", "docs/x\ny.md:1-2"])
        self.assertIn("rules/deep.json", got)
        self.assertIn("rules/list.json", got)      # a ::key into a JSON array has no top-level key
        self.assertIn("docs/big.md", got)          # over the cap: unreadable, not read whole
        self.assertEqual(len([k for k in got if "\x00" in k or "\n" in k]), 0)      # a control character in a path is refused, never echoed raw
        self.assertGreaterEqual(len(got), 4)
        for k, v in got.items():
            self.assertTrue(v.isprintable(), k)

    def test_a_failed_git_read_is_unreadable(self):
        got = entry_facts.unreadable_scopes(os.path.join(self.d, "no-repo"), ["docs/three.md:1-2"])
        self.assertEqual(list(got), ["docs/three.md"])

    def test_gather_sets_files_unreadable_for_scoped_entries_only(self):
        f = self.gather("Files: `docs/three.md:1-2`, `docs/gone.md:1-2`, `rules/bad.json::alpha`, `docs/three.md:9-12`, `docs/whole-gone.md`\n")
        self.assertEqual(sorted(f["files_unreadable"]), ["docs/gone.md", "docs/three.md", "rules/bad.json"])
        f = self.gather("Files: `docs/three.md:1-2`, `rules/ok.json::alpha`\n")
        self.assertEqual(f["files_unreadable"], {})

    def test_the_gathered_fact_makes_the_clash_not_checked(self):
        f = self.gather("Files: `docs/gone.md:1-2`\n")
        f["busy"] = [other("2128", ["docs/gone.md:50-60"])]
        bad, r = clash(f)
        self.assertEqual(len(bad), 1)
        self.assertIn("not checked", bad[0]["why"])
        self.assertIn("docs/gone.md", bad[0]["why"])
        f = self.gather("Files: `docs/three.md:1-2`\n")      # readable: disjoint lines still pass
        f["busy"] = [other("2128", ["docs/three.md:3"])]
        self.assertEqual(clash(f)[0], [])

    def test_a_non_dict_files_unreadable_is_not_checked_never_ignored(self):
        for junk in ("oops", ["docs/x.md"], 5, True):
            bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC + ":9-12"])], files_unreadable=junk))
            self.assertEqual(len(bad), 1, junk)
            self.assertIn("not checked", bad[0]["why"])
        bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC + ":9-12"])], files_unreadable=None))
        self.assertEqual(bad, [])
        bad, _ = clash(facts([DOC + ":1-5"], [other("2128", [DOC + ":9-12"])], files_unreadable={}))
        self.assertEqual(bad, [])

    def test_dot_slash_prefix_does_not_hide_an_overlap(self):
        bad, _ = clash(facts(["./" + DOC + ":1-2"], [other("2128", [DOC + ":1-2"])]))
        self.assertEqual(len(bad), 1)
        bad, _ = clash(facts([DOC + ":1-2"], [other("2128", ["./" + DOC + ":1-2"])]))
        self.assertEqual(len(bad), 1)
        bad, _ = clash(facts(["./" + DOC + "::a"], [other("2128", [DOC + "::a"])]))
        self.assertEqual(len(bad), 1)
        bad, _ = clash(facts(["./" + DOC + ":1-2"], [other("2128", [DOC + ":5-6"])]))      # still disjoint
        self.assertEqual(bad, [])
        bad, _ = clash(facts(["./" + DOC + ":1-2"], [other("2128", [DOC])]))      # whole file
        self.assertEqual(len(bad), 1)
        bad, _ = clash(facts(["./" + DOC + ":1-2"], [other("2128", [DOC + ":5-6"])], files_unreadable={DOC: "missing"}))
        self.assertEqual(len(bad), 1)

    def test_path_aliases_are_one_file(self):
        for a, b in (("docs/../docs/a.md:1-2", "docs/a.md:1-2"), ("docs//a.md:1-2", "docs/a.md:1-2"), ("docs/./a.md:1-2", "docs/a.md:1-2"),
                     ("docs/a.md:1-2", "docs/x/../a.md:1-2"), ("docs/../docs/a.md::k", "docs/a.md::k"), ("docs//a.md", "docs/a.md:1-2")):
            bad, _ = clash(facts([a], [other("2128", [b])]))
            self.assertEqual(len(bad), 1, (a, b))
        bad, _ = clash(facts(["docs/../docs/a.md:1-2"], [other("2128", ["docs/a.md:5-6"])]))      # same file, disjoint lines
        self.assertEqual(bad, [])
        bad, _ = clash(facts(["docs/A.md:1-2"], [other("2128", ["docs/a.md:1-2"])]))      # case untouched
        self.assertEqual(bad, [])

    def test_a_path_that_escapes_or_is_absolute_or_empty_is_a_bad_entry(self):
        for e in ("../x.md:1-2", "docs/../../x.md:1-2", "/etc/x.md:1-2", "docs/..:1-2", "./:1-2", "/abs.md", "../up.md"):
            bad, _ = clash(facts([e], [other("2128", ["docs/other.md:1-2"])]))
            self.assertEqual(len(bad), 1, e)
            self.assertIn("not checked", bad[0]["why"], e)
            bad, _ = clash(facts(["docs/other.md:1-2"], [other("2128", [e])]))
            self.assertEqual(len(bad), 1, e)
            self.assertIn("not checked", bad[0]["why"], e)

    def test_the_unreadable_key_is_the_normalised_path(self):
        w = os.path.join(tempfile.mkdtemp(), "r")
        os.makedirs(os.path.join(w, "docs"))
        subprocess.run(["git", "init", "-q", w], check=True)
        got = entry_facts.unreadable_scopes(w, ["docs/../docs/gone.md:1-2", "docs//gone2.md:1-2"])
        self.assertEqual(sorted(got), ["docs/gone.md", "docs/gone2.md"])
        f = facts(["docs/../docs/gone.md:1-2"], [other("2128", ["docs/gone.md:50-60"])], files_unreadable={"docs/gone.md": "missing"})
        bad, _ = clash(f)
        self.assertEqual(len(bad), 1)
        self.assertIn("not checked", bad[0]["why"])

    def test_the_git_read_uses_the_normalised_path(self):
        calls = []
        orig = entry_facts._show
        entry_facts._show = lambda repo, p: calls.append(p) or (False, "x")
        try:
            entry_facts.unreadable_scopes("/nonexistent", ["docs/../docs/a.md:1-2", "docs//a.md:3", "../out.md:1-2"])
        finally:
            entry_facts._show = orig
        self.assertEqual(calls, ["docs/a.md"])

    def test_a_control_character_path_is_a_clash_not_checked_and_the_lookup_matches(self):
        for e in ("docs/x\x01y.md:1-2", "docs/x\x7fy.md::k"):
            for mine, theirs in ((e, "docs/x\x01y.md:50-60"), (e, "docs/other.md:1-2")):
                bad, _ = clash(facts([mine], [other("2128", [theirs])]))
                self.assertEqual(len(bad), 1, (mine, theirs))
                self.assertIn("not checked", bad[0]["why"])
                self.assertTrue(bad[0]["why"].isprintable())
        bad, _ = clash(facts(["docs/x\x01y.md:1-2"], [other("2128", ["docs/x\x01y.md:50-60"])], files_unreadable={"docs/x\\x01y.md": "the path has a control character"}))
        self.assertEqual(len(bad), 1)
        self.assertIn("not checked", bad[0]["why"])


import multiprocessing  # noqa: E402
import random  # noqa: E402
import time  # noqa: E402

N = 5000


def bounded(fn, secs=5):
    """-> (result, seconds). fn runs in a forked child with a 5 s limit (a signal cannot interrupt a regex in C): a hang kills the child and fails the test."""
    ctx = multiprocessing.get_context("fork")
    rx, tx = ctx.Pipe(False)

    def run():
        try:
            tx.send(("ok", fn()))
        except BaseException as e:      # noqa: BLE001
            tx.send(("err", repr(e)))
    pr = ctx.Process(target=run, daemon=True)
    t = time.time()
    pr.start()
    pr.join(secs)
    dt = time.time() - t
    if pr.is_alive():
        pr.kill()
        pr.join()
        raise AssertionError("hang: no answer within %s s" % secs)
    kind, val = rx.recv()
    if kind == "err":
        raise AssertionError(val)
    return val, dt


def long_paths():
    return {"segments": "/".join(["a"] * N) + ".md", "dotdot": "../" * N + "x.md", "adotdot": "a/../" * N + "x.md", "key": "x/" * 10 + "y" * 5000}


class Redos2205(unittest.TestCase):
    def un(self, specs):
        return entry_facts.unreadable_scopes("/nonexistent-repo", specs)

    def test_long_paths_with_a_scope_are_a_bad_entry_not_a_hang(self):
        from bifrost.entry_check import scope_clash
        for name, p in long_paths().items():
            for suffix in (":1-2", "::k", ":1-2:", ":x"):
                for theirs in ([DOC + ":1-5"], [p + suffix], [p]):
                    got, dt = bounded(lambda: scope_clash([p + suffix], theirs))
                    self.assertLess(dt, 1, (name, suffix))
                    self.assertTrue(got and all(nc for _t, nc in got), (name, suffix))
                    self.assertTrue(all(len(t) < 400 and t.isprintable() for t, _nc in got))

    def test_long_paths_through_the_row_check_are_not_checked(self):
        for name, p in long_paths().items():
            (bad, r), dt = bounded(lambda: clash(facts([p + ":1-2"], [other("2128", [p + ":1-2"])])))
            self.assertLess(dt, 1, name)
            self.assertEqual(len(bad), 1, name)
            self.assertIn("not checked", bad[0]["why"].lower())
            self.assertLess(len(bad[0]["why"]), 1500)

    def test_long_paths_through_files_scoped_and_unreadable_scopes(self):
        for name, p in long_paths().items():
            for entry in (p + ":1-2", p + "::k", p):
                def work():
                    specs, _w = entry_facts.files_scoped("Files: `%s`\n" % entry)
                    un = self.un(specs + [entry])
                    return clash(facts(specs + [entry], [other("2128", specs + [entry])], files_unreadable=un))[0]
                bad, dt = bounded(work)
                self.assertLess(dt, 1, (name, entry))
                self.assertEqual(len(bad), 1, (name, entry))
                self.assertIn("not checked", bad[0]["why"].lower())

    def test_a_long_but_sane_path_still_compares(self):
        p = "/".join(["d"] * 100) + "/f.md"
        def work():
            return clash(facts([p + ":1-5"], [other("2128", [p + ":3-9"])]))[0], clash(facts([p + ":1-5"], [other("2128", [p + ":6-9"])]))[0]
        (bad, none), _dt = bounded(work)
        self.assertEqual(len(bad), 1)
        self.assertIn("3-5", bad[0]["why"])
        self.assertEqual(none, [])

    def test_an_open_pr_row_clashes_whole_file_with_the_hunks_words(self):
        bad, r = clash(facts([DOC + ":10-20"], open_pr_files={"2128": {"pr": 5, "files": [DOC + ":500-600", SWEEP + "::k"]}}))
        self.assertEqual(len(bad), 1)
        w = bad[0]["why"]
        for s in ("2128", "#5", DOC, "hunks NOT CHECKED", "whole-file", "stored diff is not read"):
            self.assertIn(s, w)
        self.assertEqual(r["reason"], "clash")
        self.assertNotIn("500-600", w)      # the other row's scope is not used
        bad, _ = clash(facts([DOC + ":10-20"], [other("2128", [DOC + ":500-600"])]))      # a row with no open PR: scopes still decide
        self.assertEqual(bad, [])


def old_scope_clash(mine, theirs, unreadable=None, whole_theirs=False):
    """The round-4 nested-loop logic, kept inline as the oracle: -> the same list scope_clash returns."""
    from bifrost.entry_check import _spec, _same, _esc, NC
    junk = unreadable is not None and not isinstance(unreadable, dict)
    unreadable = unreadable if isinstance(unreadable, dict) else {}
    a = [_spec(e) for e in mine]
    b = [_spec(e) for e in theirs]
    if whole_theirs:
        b = [(pb, None if sb != "bad" else "bad", wb) for pb, sb, wb in b]
    out = {}
    for pa, sa, wa in a:
        for pb, sb, wb in b:
            if pa is not None and pb is not None and pa != pb:
                continue
            path = pa if pa is not None else pb
            note = None
            if sa == "bad" or sb == "bad":
                note = wa or wb
            elif junk:
                note = "the unreadable-files fact was not a record"
            elif path in unreadable:
                note = "the file could not be read: " + _esc(unreadable[path])
            elif sa is None or sb is None:
                text = None
            elif sa[0] == "lines" and sb[0] == "lines":
                lo, hi = max(sa[1], sb[1]), min(sa[2], sb[2])
                if lo > hi:
                    continue
                text = "lines %s-%s" % (lo, hi)
            elif sa[0] == "key" and sb[0] == "key":
                if not _same(sa[1], sb[1]):
                    continue
                text = "key " + _esc(sa[1] if len(sa[1]) <= len(sb[1]) else sb[1])
            else:
                note = "a line range and a key of the same file cannot be compared"
            path = "?" if path is None else path
            out.setdefault((path, note is not None), set()).add(NC + note if note else text)
    return [(_esc(p, 120) + ((": " + "; ".join(sorted(x for x in v if x))) if any(v) else ""), nc) for (p, nc), v in sorted(out.items())]


class Quadratic2205(unittest.TestCase):
    def test_files_scoped_60000_distinct_paths(self):
        body = "Files: " + ", ".join("`d/f%d.py`" % i for i in range(60000)) + "\n"
        assert len(body) > 700000

        def run():
            specs, _why = entry_facts.files_scoped(body)
            return len(specs), specs[:2], specs[-1]
        (n, head, last), dt = bounded(run)
        self.assertEqual(n, 60000)
        self.assertEqual(head, ["d/f0.py", "d/f1.py"])      # sorted, as files_status gives them
        self.assertEqual(last, sorted("d/f%d.py" % i for i in range(60000))[-1])

    def test_files_scoped_order_and_scopes_unchanged(self):
        body = "Files: `x/a.py:5-9`, `x/b.py`, `x/a.py:20-30`, `x/c.md::key`\n"
        specs, _w = entry_facts.files_scoped(body)
        self.assertEqual(specs, ["x/a.py:20-30", "x/a.py:5-9", "x/b.py", "x/c.md::key"])

    def test_4000_x_4000_disjoint_lines_one_file(self):
        mine = ["f.py:%d-%d" % (i * 10 + 1, i * 10 + 4) for i in range(4000)]
        theirs = ["f.py:%d-%d" % (i * 10 + 6, i * 10 + 9) for i in range(4000)]
        got, dt = bounded(lambda: scope_clash(mine, theirs))
        self.assertEqual(got, [])
        self.assertLess(dt, 1.0)

    def test_4000_x_4000_one_overlap_names_it(self):
        mine = ["f.py:%d-%d" % (i * 10 + 1, i * 10 + 4) for i in range(4000)]
        theirs = ["f.py:%d-%d" % (i * 10 + 6, i * 10 + 9) for i in range(4000)] + ["f.py:5-5"]
        mine.append("f.py:5-5")
        got, dt = bounded(lambda: scope_clash(mine, theirs))
        self.assertEqual(got, [("f.py: lines 5-5", False)])
        self.assertLess(dt, 1.0)

    def test_4000_x_4000_keys_and_bare_and_bad(self):
        mine = ["f.py::k%d" % i for i in range(4000)]
        theirs = ["f.py::j%d" % i for i in range(4000)]
        got, dt = bounded(lambda: scope_clash(mine, theirs))
        self.assertEqual(got, [])
        self.assertLess(dt, 1.0)
        got, dt = bounded(lambda: scope_clash(mine, theirs + ["f.py"]))
        self.assertEqual(len(got), 1)
        self.assertLess(dt, 1.0)
        got, dt = bounded(lambda: scope_clash(mine + ["f.py:x"] * 3000, theirs))
        self.assertEqual([n for _t, n in got], [True])
        self.assertLess(dt, 1.0)

    def test_4000_x_4000_all_overlapping_answers_in_time(self):
        mine = ["f.py:%d-%d" % (i + 1, i + 5000) for i in range(4000)]
        theirs = ["f.py:%d-%d" % (i + 2, i + 6000) for i in range(4000)]
        got, dt = bounded(lambda: [(len(t), n) for t, n in scope_clash(mine, theirs)])      # a small result: a big one would block the child's pipe
        self.assertEqual(len(got), 2)      # a clash is answered (the listed pairs are over the budget: a NOT CHECKED line)
        self.assertLess(dt, 3.0)

    def test_over_5000_entries_on_one_side_is_not_checked(self):
        many = ["g%d.py" % i for i in range(5001)]
        for mine, theirs in ((many, ["x.py"]), (["x.py"], many)):
            got, dt = bounded(lambda: scope_clash(mine, theirs))
            self.assertEqual(len(got), 1)
            self.assertTrue(got[0][1])
            self.assertIn("too many entries", got[0][0])
            self.assertLess(dt, 1.0)
        got, _ = bounded(lambda: scope_clash(many[:5000], ["g1.py"]))
        self.assertEqual(got, [("g1.py", False)])

    def test_the_cap_reaches_the_gate_as_a_clash(self):
        many = ["g%d.py" % i for i in range(5001)]
        (r, _), dt = bounded(lambda: clash(facts(many, [other("2128", ["x.py"])])))
        self.assertEqual(len(r), 1)
        self.assertIn("too many entries", r[0]["why"])

    def test_random_equivalence_with_the_nested_loop(self):
        rnd = random.Random(2205)
        files = ["a.py", "b/c.py", "d.md"]
        pool_k = ["k", "k.x", "k.x.y", "j", "kk", "k.xy"]

        def entry():
            t = rnd.random()
            f = rnd.choice(files)
            if t < 0.12:
                return f
            if t < 0.5:
                a = rnd.randint(1, 12)
                return "%s:%d-%d" % (f, a, a + rnd.randint(0, 5)) if rnd.random() < 0.8 else "%s:%d" % (f, a)
            if t < 0.78:
                return "%s::%s" % (f, rnd.choice(pool_k))
            return rnd.choice(["%s:9-2" % f, "%s:zz" % f, ":3-4", "", 7, "x y.py:1-2", "../a.py:1-2", "./a.py"])
        for i in range(300):
            mine = [entry() for _ in range(rnd.randint(0, 6))]
            theirs = [entry() for _ in range(rnd.randint(0, 6))]
            unread = rnd.choice([None, None, {}, {"a.py": "gone"}, "junk"])
            wt = rnd.random() < 0.3
            self.assertEqual(scope_clash(mine, theirs, unread, wt), old_scope_clash(mine, theirs, unread, wt), (i, mine, theirs, unread, wt))


if __name__ == "__main__":
    unittest.main()
