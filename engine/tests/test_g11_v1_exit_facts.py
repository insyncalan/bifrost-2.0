"""Row 1987 (G11, V1 gap C-exit-facts): tools/exit_facts.py builds the exit_check facts file that tools/exit_tick.py --facts reads, from the facts of tools/gh_facts_collect.py (row 1881),
the READY_FOR_QA signal of the feed run log (row 1968), the ticket body (its DoD lines name the tests) and the PR diff in the tower mirror.
Everything runs on temp files and fakes (and a real git repo in a temp folder): no live KV, no GitHub, no Dum-E, no wo.py, no network."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import exit_check, exit_driver  # noqa: E402
import exit_facts  # noqa: E402
import exit_tick  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
H, OTHER = "a" * 40, "b" * 40
BODY = "Row 1987\nDoD-1 | the entry | engine/tests/test_g11_v1_exit_facts.py::Entry::test_a\nDoD-2 | the other | tests/test_z.py::test_b\nnot a dod line"
CHANGED = ["tests/test_g11_v1_exit_facts.py::test_a", "tests/test_z.py::test_b"]


def gh(ticket="1987", head=H, pr=7, tests="pass", scan="pass", repo=BIFROST, read_at="2026-12-03T00:00:00+04:00", sha=None):
    return {"ticket": ticket, "pr": pr, "head_sha": head, "head8": head[:8], "read_at": read_at, "repo": repo,
            "approvals": {"pr": pr, "sha": sha or head, "tests": tests, "scan": scan, "read_approve_head": "not checked"}}


def sig(ticket="1987", head=H, pr=7):
    return {"head": head, "pr": pr, "ticket": ticket, "actor": "builder-login", "time": "2026-12-03T00:00:00+04:00"}


def entry(ticket="1987", signal=None, facts=None, body=BODY, changed=lambda head: list(CHANGED)):
    return exit_facts.entry(ticket, sig() if signal is None else signal, gh() if facts is None else facts, body, changed)


class Entry(unittest.TestCase):
    def test_a_passing_head_gives_pass_and_clean_records_on_that_head(self):
        e = entry()
        self.assertEqual(e["head"], H)
        self.assertEqual(e["ticket"], "1987")
        self.assertEqual(e["ready_for_qa"], sig())
        self.assertEqual(e["pre_ci"], {"head": H, "result": "pass"})
        self.assertEqual(e["scan"], {"head": H, "result": "clean"})

    def test_a_failed_tests_run_gives_fail_not_pass(self):
        e = entry(facts=gh(tests="fail"))
        self.assertEqual(e["pre_ci"], {"head": H, "result": "fail"})
        self.assertEqual(exit_check.exit_check(e)["result"], "fail")

    def test_a_failed_scan_gives_fail_not_clean(self):
        e = entry(facts=gh(scan="fail"))
        self.assertEqual(e["scan"], {"head": H, "result": "fail"})
        self.assertEqual(exit_check.exit_check(e)["result"], "fail")

    def test_a_check_that_was_not_read_leaves_the_ticket_out(self):
        for kw in ({"tests": "not checked"}, {"scan": "not checked"}, {"tests": None}, {"scan": "passed"}, {"tests": "PASS"}):
            with self.assertRaises(exit_facts.NotChecked, msg=kw):
                entry(facts=gh(**kw))

    def test_the_exit_check_passes_on_the_entry_when_every_record_says_so(self):
        got = exit_check.exit_check(entry())
        self.assertEqual((got["result"], got["failing"]), ("pass", []))


class Signal(unittest.TestCase):
    def test_facts_for_another_head_than_the_event_are_not_checked(self):
        with self.assertRaises(exit_facts.NotChecked) as c:
            entry(facts=gh(head=OTHER))
        self.assertIn("head", str(c.exception))

    def test_another_pr_than_the_event_is_not_checked(self):
        with self.assertRaises(exit_facts.NotChecked) as c:
            entry(facts=gh(pr=8))
        self.assertIn("PR", str(c.exception))

    def test_another_ticket_than_the_event_is_not_checked(self):
        with self.assertRaises(exit_facts.NotChecked):
            entry(facts=gh(ticket="1988"))

    def test_no_event_or_a_malformed_one_is_not_checked(self):
        for bad in (None, {}, {"head": H}, sig(head="short"), sig(pr=0), dict(sig(), pr=True), dict(sig(), pr="7"), dict(sig(), ticket="1988")):
            with self.assertRaises(exit_facts.NotChecked, msg=bad):
                exit_facts.entry("1987", bad, gh(), BODY, lambda head: list(CHANGED))

    def test_a_signal_with_no_actor_or_time_as_text_is_not_checked_and_never_written(self):
        for k, v in (("time", float("nan")), ("actor", float("nan")), ("time", None), ("actor", ""), ("time", 5)):
            with self.assertRaises(exit_facts.NotChecked, msg=(k, v)):
                exit_facts.entry("1987", dict(sig(), **{k: v}), gh(), BODY, lambda head: list(CHANGED))

    def test_a_fact_of_the_clark_repo_is_not_checked(self):
        for repo in ("code", None, "insyncalan/clark", ""):
            with self.assertRaises(exit_facts.NotChecked, msg=repo):
                entry(facts=gh(repo=repo))

    def test_approvals_for_another_commit_than_the_head_are_not_checked(self):
        with self.assertRaises(exit_facts.NotChecked):
            entry(facts=gh(sha=OTHER))

    def test_facts_that_are_not_an_object_are_not_checked(self):
        for bad in (None, [], "x", 5):
            with self.assertRaises(exit_facts.NotChecked, msg=bad):
                exit_facts.entry("1987", sig(), bad, BODY, lambda head: list(CHANGED))


class Named(unittest.TestCase):
    def test_named_tests_come_from_the_dod_lines_with_the_class_segment_dropped(self):
        self.assertEqual(entry()["named_tests"], CHANGED)

    def test_the_same_test_twice_is_listed_once(self):
        body = BODY + "\nDoD-3 | again | tests/test_z.py::test_b"
        self.assertEqual(entry(body=body)["named_tests"], CHANGED)

    def test_a_ticket_with_no_dod_line_is_not_checked_never_an_empty_list(self):
        for body in ("Row 1987\nno dod here", "", None, 5, ["DoD-1 | x | tests/test_z.py::test_b"]):
            with self.assertRaises(exit_facts.NotChecked, msg=body):
                entry(body=body)

    def test_an_id_of_the_wrong_shape_makes_the_ticket_not_checked(self):
        with self.assertRaises(exit_facts.NotChecked) as c:
            entry(body=BODY + "\nDoD-3 | bad | the login test")
        self.assertIn("DoD", str(c.exception))

    def test_a_dod_line_without_a_bar_is_not_checked_not_ignored(self):
        with self.assertRaises(exit_facts.NotChecked) as c:
            entry(body=BODY + "\nDoD-3 tests/test_z.py::test_c")
        self.assertIn("|", str(c.exception))

    def test_too_many_tests_or_a_too_long_id_is_not_checked(self):
        many = "\n".join("DoD-%d | x | tests/test_z.py::test_n%d" % (i, i) for i in range(exit_facts.MAX_TESTS + 1))
        with self.assertRaises(exit_facts.NotChecked):
            entry(body=many)
        with self.assertRaises(exit_facts.NotChecked):
            entry(body="DoD-1 | x | tests/test_z.py::test_" + "a" * 400)
        ok = "\n".join("DoD-%d | x | tests/test_z.py::test_n%d" % (i, i) for i in range(exit_facts.MAX_TESTS))
        self.assertEqual(len(entry(body=ok)["named_tests"]), exit_facts.MAX_TESTS)

    def test_a_hundred_thousand_repeated_dod_lines_are_fast(self):
        import time
        body = "\n".join(["DoD-1 | x | tests/test_z.py::test_b"] * 100000)
        t0 = time.time()
        self.assertEqual(entry(body=body)["named_tests"], ["tests/test_z.py::test_b"])
        self.assertLess(time.time() - t0, 5)

    def test_a_named_test_the_diff_does_not_hold_is_left_to_exit_check_to_fail(self):
        e = entry(changed=lambda head: ["tests/test_z.py::test_b"])
        self.assertEqual(e["named_tests"], CHANGED)
        got = exit_check.exit_check(e)
        self.assertEqual(got["result"], "fail")
        self.assertIn("named_tests_in_change", [f["check"] for f in got["failing"]])


class Changed(unittest.TestCase):
    def test_the_reader_is_asked_for_the_head_of_the_event(self):
        asked = []
        e = entry(changed=lambda head: asked.append(head) or list(CHANGED))
        self.assertEqual(asked, [H])
        self.assertEqual((e["tests_changed"], e["tests_in_change"]), (CHANGED, CHANGED))

    def test_a_reader_that_raises_or_gives_no_list_is_not_checked_with_no_traceback(self):
        def boom(head):
            raise RuntimeError("git failed /secret/path")
        for reader in (boom, lambda head: None, lambda head: "x", lambda head: [1], lambda head: ["a", None]):
            with self.assertRaises(exit_facts.NotChecked) as c:
                entry(changed=reader)
            self.assertNotIn("/secret", str(c.exception))

    def test_an_empty_list_is_a_read_result_not_an_error(self):
        self.assertEqual(entry(changed=lambda head: [])["tests_changed"], [])

    def test_the_reader_is_not_called_when_an_earlier_part_failed(self):
        called = []
        with self.assertRaises(exit_facts.NotChecked):
            entry(facts=gh(head=OTHER), changed=lambda head: called.append(head) or [])
        self.assertEqual(called, [])


def git(*a, cwd=None, env=None):
    p = subprocess.run(["git"] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


class Mirror(unittest.TestCase):
    def test_the_default_reader_lists_the_tests_the_head_adds_against_main_in_a_bare_mirror(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            work, mirror = os.path.join(d, "w"), os.path.join(d, "mirror")
            bare = os.path.join(mirror, "insyncalan__bifrost-2.0.git")
            os.makedirs(os.path.join(work, "engine", "tests"))
            git("init", "-q", "-b", "main", cwd=work, env=env)

            def put(name, text):
                with open(os.path.join(work, name), "w") as f:
                    f.write(text)
            put("engine/tests/test_old.py", "def test_kept():\n    pass\n")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "base", cwd=work, env=env)
            git("checkout", "-q", "-b", "feat", cwd=work, env=env)
            put("engine/tests/test_new.py", "def test_added():\n    pass\n\n\nclass K:\n    def test_in_class(self):\n        pass\n")
            put("engine/tests/test_old.py", "def test_kept():\n    pass\n\n\ndef test_changed_later():\n    pass\n")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "feature", cwd=work, env=env)
            head = git("rev-parse", "HEAD", cwd=work, env=env)
            git("checkout", "-q", "main", cwd=work, env=env)
            put("engine/tests/test_main_later.py", "def test_main_only():\n    pass\n")
            git("add", "-A", cwd=work, env=env)
            git("commit", "-qm", "main moves", cwd=work, env=env)
            tip = git("rev-parse", "HEAD", cwd=work, env=env)
            git("clone", "-q", "--bare", work, bare, env=env)
            git("fetch", "-q", work, "feat", env=env, cwd=bare)
            git("update-ref", "refs/mirror/heads/main", tip, cwd=bare, env=env)
            old = os.environ.get("DUME_MIRROR")
            os.environ["DUME_MIRROR"] = mirror
            try:
                got = exit_facts.mirror_changed()(head)
                gone = exit_facts.mirror_changed(os.path.join(d, "no_such_dir"))
            finally:
                if old is None:
                    del os.environ["DUME_MIRROR"]
                else:
                    os.environ["DUME_MIRROR"] = old
            self.assertEqual(got, ["tests/test_new.py::test_added", "tests/test_new.py::test_in_class", "tests/test_old.py::test_changed_later"])      # main's own test_main_only is not the PR's
            with self.assertRaises(exit_facts.NotChecked):
                gone(head)

    def test_a_mirror_that_cannot_be_read_or_a_head_not_in_it_is_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(exit_facts.NotChecked) as c:
                exit_facts.mirror_changed(os.path.join(d, "none"))(H)
            self.assertIn("mirror", str(c.exception))
            mirror = os.path.join(d, "m")
            os.makedirs(mirror)
            git("init", "-q", "--bare", os.path.join(mirror, "insyncalan__bifrost-2.0.git"))      # a mirror with no main ref and no such commit
            with self.assertRaises(exit_facts.NotChecked) as c:
                exit_facts.mirror_changed(mirror)(H)
            self.assertIn("git failed", str(c.exception))
            self.assertNotIn(d, str(c.exception))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, obj, raw=None):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w") as f:
            f.write(raw if raw is not None else json.dumps(obj))
        return p

    def test_the_newest_read_at_of_a_ticket_wins(self):
        self.write("1987-aaaaaaaa.json", {"1987": gh(read_at="2026-12-03T00:00:00+04:00")})
        self.write("1987-bbbbbbbb.json", {"1987": gh(head=OTHER, read_at="2026-12-03T00:05:00+04:00")})
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertEqual(facts["1987"]["head_sha"], OTHER)
        self.assertEqual(nc, [])

    def test_two_heads_with_the_same_read_at_are_not_checked(self):
        self.write("1987-aaaaaaaa.json", {"1987": gh()})
        self.write("1987-bbbbbbbb.json", {"1987": gh(head=OTHER)})
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertNotIn("1987", facts)
        self.assertEqual([x["ticket"] for x in nc], ["1987"])

    def test_a_bad_file_is_not_checked_and_the_good_ones_are_still_read(self):
        self.write("1987-aaaaaaaa.json", {"1987": gh()})
        self.write("1988-cccccccc.json", None, raw="{not json")
        self.write("1989-dddddddd.json", [1, 2])
        os.symlink(os.path.join(self.tmp.name, "1987-aaaaaaaa.json"), os.path.join(self.tmp.name, "1990-eeeeeeee.json"))
        self.write("notes.txt", None, raw="x")
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertEqual(sorted(facts), ["1987"])
        self.assertEqual(len(nc), 3)
        self.assertTrue(all(isinstance(x["why"], str) and "Traceback" not in x["why"] for x in nc))

    def test_a_folder_that_cannot_be_read_is_not_checked(self):
        with self.assertRaises(exit_facts.NotChecked):
            exit_facts.newest_gh_facts(os.path.join(self.tmp.name, "nope"))

    def test_read_at_is_compared_as_a_time_not_as_text(self):
        self.write("1987-aaaaaaaa.json", {"1987": gh(read_at="2026-12-03T00:30:00+04:00")})      # = 2026-12-02 20:30 UTC, but sorts after the next one as text
        self.write("1987-bbbbbbbb.json", {"1987": gh(head=OTHER, read_at="2026-12-02T21:00:00Z")})
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertEqual(facts["1987"]["head_sha"], OTHER)
        self.assertEqual(nc, [])

    def test_a_read_at_that_does_not_parse_is_not_checked(self):
        for bad in ("yesterday", "", "2026-13-45T00:00:00Z", "9" * 30):
            self.write("1987-aaaaaaaa.json", {"1987": gh(read_at=bad)})
            facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
            self.assertEqual(facts, {}, bad)
            self.assertEqual([x["ticket"] for x in nc], ["1987"], bad)

    def test_two_files_with_the_same_time_and_different_facts_are_not_checked(self):
        self.write("1987-aaaaaaaa.json", {"1987": gh()})
        self.write("1987-bbbbbbbb.json", {"1987": gh(tests="fail")})      # same head, same read_at, different tests value
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertEqual(facts, {})
        self.assertEqual([x["ticket"] for x in nc], ["1987"])

    def test_the_ticket_in_the_file_name_must_be_the_key(self):
        self.write("1988-aaaaaaaa.json", {"1987": gh()})
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertEqual(facts, {})
        self.assertEqual(len(nc), 1)

    def test_a_ticket_key_that_differs_from_the_file_ticket_is_not_taken(self):
        self.write("1987-aaaaaaaa.json", {"1987": gh(ticket="1988")})
        facts, nc = exit_facts.newest_gh_facts(self.tmp.name)
        self.assertEqual(facts, {})
        self.assertEqual(len(nc), 1)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = []
        self.gh = os.path.join(self.tmp.name, "gh")
        os.makedirs(self.gh)
        self.dest = os.path.join(self.tmp.name, "exit-facts.json")
        self.bodies = os.path.join(self.tmp.name, "bodies.json")
        self.runlog = os.path.join(self.tmp.name, "runs.jsonl")
        self.db = os.path.join(self.tmp.name, "ledger.db")
        self.tickets = {}

    def put(self, ticket, facts, body=BODY, signal=True):
        with open(os.path.join(self.gh, "%s-%s.json" % (ticket, facts["head_sha"][:8])), "w") as f:
            json.dump({ticket: facts}, f)
        try:
            with open(self.bodies) as f:
                b = json.load(f)
        except OSError:
            b = {}
        b[ticket] = body
        with open(self.bodies, "w") as f:
            json.dump(b, f)
        self.tickets[ticket] = {"stage": 2, "ready_for_qa": sig(ticket, facts["head_sha"], facts["pr"]) if signal else None, "builder": "Cap"}

    def run_tool(self, *extra, changed=None, reader=None):
        argv = ["--gh-facts", self.gh, "--bodies", self.bodies, "--runlog", self.runlog, "--db", self.db, "--out", self.dest] + list(extra)
        return exit_facts.main(argv, out=self.out.append, tickets_reader=reader or (lambda runlog, db: (self.tickets, [])), changed_reader=changed or (lambda head: list(CHANGED)))



class Main(Base):
    def test_dry_is_the_default_nothing_is_written(self):
        self.put("1987", gh())
        rc = self.run_tool()
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.dest))
        self.assertEqual(self.out[-1], "exit_facts tickets=1 entries=1 not_checked=0 written=-")

    def test_write_writes_one_file_with_only_complete_entries(self):
        self.put("1987", gh())
        self.put("1988", gh(ticket="1988", head=OTHER, pr=9, tests="not checked"))
        rc = self.run_tool("--write")
        self.assertEqual(rc, 2)
        with open(self.dest) as f:
            got = json.load(f)
        self.assertEqual(sorted(got), ["1987"])
        self.assertTrue(any(l.startswith("NOT CHECKED: 1988") for l in self.out), self.out)
        self.assertEqual(self.out[-1], "exit_facts tickets=2 entries=1 not_checked=1 written=%s" % self.dest)

    def test_a_second_run_rewrites_the_whole_file_no_old_entry_stays(self):
        self.put("1987", gh())
        self.assertEqual(self.run_tool("--write"), 0)
        self.tickets.clear()
        self.assertEqual(self.run_tool("--write"), 0)
        with open(self.dest) as f:
            self.assertEqual(json.load(f), {})

    def test_the_file_is_replaced_atomically_no_temp_file_stays(self):
        self.put("1987", gh())
        self.run_tool("--write")
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["bodies.json", "exit-facts.json", "gh"])

    def test_a_ticket_with_no_signal_or_no_facts_or_no_body_is_not_checked(self):
        self.put("1987", gh(), signal=False)
        self.tickets["1990"] = {"stage": 2, "ready_for_qa": sig("1990", OTHER, 3), "builder": None}
        rc = self.run_tool("--write")
        self.assertEqual(rc, 2)
        with open(self.dest) as f:
            self.assertEqual(json.load(f), {})
        self.assertEqual(len([l for l in self.out if l.startswith("NOT CHECKED")]), 2)

    def test_a_ticket_in_the_run_log_but_not_in_the_bodies_file_is_not_checked(self):
        self.put("1987", gh())
        with open(self.bodies, "w") as f:
            json.dump({}, f)
        self.assertEqual(self.run_tool("--write"), 2)
        self.assertTrue(any("body" in l for l in self.out if l.startswith("NOT CHECKED")))

    def test_the_signal_source_that_cannot_be_read_is_one_not_checked_line_exit_2(self):
        def boom(runlog, db):
            raise OSError("no such file /secret")
        self.assertEqual(self.run_tool("--write", reader=boom), 2)
        self.assertFalse(os.path.exists(self.dest))
        self.assertEqual(len(self.out), 2)
        self.assertTrue(self.out[0].startswith("NOT CHECKED: "), self.out)
        self.assertNotIn("/secret", " ".join(self.out))

    def test_the_written_file_has_mode_0600(self):
        self.put("1987", gh())
        self.run_tool("--write")
        self.assertEqual(os.stat(self.dest).st_mode & 0o777, 0o600)

    def test_help_returns_2(self):
        self.assertEqual(exit_facts.main(["--help"], out=self.out.append), 2)

    def test_a_bad_argument_is_exit_2_and_writes_nothing(self):
        self.assertEqual(exit_facts.main(["--write"], out=self.out.append), 2)
        self.assertFalse(os.path.exists(self.dest))

    def test_a_nan_in_the_signal_is_one_not_checked_line_in_dry_too_never_a_crash(self):
        self.put("1987", gh())
        self.tickets["1987"]["ready_for_qa"]["time"] = float("nan")
        for extra in ((), ("--write",)):
            del self.out[:]
            self.assertEqual(self.run_tool(*extra), 2, extra)
            self.assertTrue(self.out[0].startswith("NOT CHECKED: 1987"), self.out)
            if not extra:
                self.assertFalse(os.path.exists(self.dest))

    def test_a_lone_surrogate_or_newline_in_a_name_never_reaches_the_output_raw(self):
        self.put("1987", gh())
        self.tickets["19\ud800\nexit_facts tickets=9 entries=9 not_checked=0 written=-"] = {"stage": 2, "ready_for_qa": sig(), "builder": None}
        self.assertEqual(self.run_tool(), 2)
        for line in self.out:
            line.encode("utf-8")      # raises on a lone surrogate
            self.assertNotIn("\n", line)
        self.assertEqual(len([l for l in self.out if l.startswith("exit_facts ")]), 1)

    def test_an_output_path_that_is_not_a_regular_file_is_refused_in_dry_too(self):
        self.put("1987", gh())
        os.mkdir(self.dest)
        for extra in ((), ("--write",)):
            del self.out[:]
            self.assertEqual(self.run_tool(*extra), 2, extra)
            self.assertTrue(any(l.startswith("NOT CHECKED:") and "regular" in l for l in self.out), self.out)
            self.assertTrue(os.path.isdir(self.dest))
        os.rmdir(self.dest)
        os.mkfifo(self.dest)
        self.assertEqual(self.run_tool("--write"), 2)
        import stat as _st
        self.assertTrue(_st.S_ISFIFO(os.lstat(self.dest).st_mode))

    def test_the_output_file_is_never_a_symlink_or_folder(self):
        self.put("1987", gh())
        target = os.path.join(self.tmp.name, "elsewhere.json")
        with open(target, "w") as f:
            f.write("keep")
        os.symlink(target, self.dest)
        self.assertEqual(self.run_tool("--write"), 2)
        with open(target) as f:
            self.assertEqual(f.read(), "keep")


class EndToEnd(Base):
    """AP6: the producer's file is what tools/exit_tick.py reads. A failed or missing check never becomes a pass; a hand-made file stays possible (the LIMIT of rows 1968 and 1984)."""

    def drive(self):
        with open(self.dest) as f:
            facts = json.load(f)
        _, facts, bad = exit_tick._signal_matches(self.tickets, facts)
        self.assertEqual(bad, [])
        return exit_tick.drive(self.tickets, lambda t: facts.get(t))

    def test_the_producer_output_gives_a_pass_event_for_a_passing_head(self):
        self.put("1987", gh())
        self.assertEqual(self.run_tool("--write"), 0)
        rep = self.drive()
        self.assertEqual([(e["ticket"], e["event"]["result"], e["event"]["head"]) for e in rep["events"]], [("1987", "pass", H)])
        self.assertEqual(rep["not_checked"], [])

    def test_a_failed_check_gives_a_fail_event_and_a_builder_job_never_a_pass(self):
        for kw in ({"tests": "fail"}, {"scan": "fail"}):
            self.put("1987", gh(**kw))
            self.assertEqual(self.run_tool("--write"), 0, kw)
            rep = self.drive()
            self.assertEqual([e["event"]["result"] for e in rep["events"]], ["fail"], kw)
            self.assertEqual(len(rep["jobs"]), 1)

    def test_a_check_that_was_not_read_gives_no_event_at_all(self):
        self.put("1987", gh(scan="not checked"))
        self.assertEqual(self.run_tool("--write"), 2)
        rep = self.drive()
        self.assertEqual(rep["events"], [])
        self.assertEqual([x["ticket"] for x in rep["not_checked"]], ["1987"])

    def test_a_named_test_missing_from_the_diff_gives_a_fail_event(self):
        self.put("1987", gh())
        self.assertEqual(self.run_tool("--write", changed=lambda head: ["tests/test_z.py::test_b"]), 0)
        rep = self.drive()
        self.assertEqual([e["event"]["result"] for e in rep["events"]], ["fail"])

    def test_limit_a_hand_made_file_that_says_pass_still_passes(self):
        forged = {"1987": {"ticket": "1987", "head": H, "ready_for_qa": sig(), "named_tests": CHANGED, "tests_in_change": CHANGED, "tests_changed": CHANGED,
                           "pre_ci": {"head": H, "result": "pass"}, "scan": {"head": H, "result": "clean"}}}
        self.tickets["1987"] = {"stage": exit_driver.STAGE, "ready_for_qa": sig(), "builder": "Cap"}
        rep = exit_tick.drive(self.tickets, lambda t: forged.get(t))
        self.assertEqual([e["event"]["result"] for e in rep["events"]], ["pass"])


class Doc(unittest.TestCase):
    def test_the_install_doc_names_the_flags_the_sources_and_the_limits(self):
        with open(os.path.join(ROOT, "docs", "exit-facts-install.md")) as f:
            text = f.read()
        for want in ("--gh-facts", "--bodies", "--runlog", "--db", "--out", "--write", "--mirror", "DoD-", "gh_facts_collect", "exit_tick.py --facts", "dry", "NOT CHECKED", "not run against the live", "0600", "returns 2", "read-only git"):
            self.assertIn(want, text, want)


class Honesty(unittest.TestCase):
    METHODS = None

    def test_the_test_names_of_this_file_are_pinned_and_no_test_is_skipped(self):
        with open(__file__) as f:
            src = f.read()
        body = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body))
        self.assertEqual(len(re.findall(r"(?m)^    def test_", src)), 57)


if __name__ == "__main__":
    unittest.main()
