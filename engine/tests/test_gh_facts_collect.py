"""gh_facts_collect: the CLI with a fake client (no dume, no GitHub): dry by default, atomic write, stale head refused, rate limit = NOT CHECKED, reads only."""
import copy
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import gh_facts_collect as c  # noqa: E402
from test_gh_facts import PR, CHECKS, COMMENTS, OLD_CHECKS, LIMITED, H  # noqa: E402
from gh_facts_samples import REAL_PRGET, REAL_CHECKS, REAL_COMMENTS, REAL_PRLIST  # noqa: E402

H2 = "c" * 40


class Fake:
    def __init__(self, pr=PR, checks=CHECKS, comments=COMMENTS, boom=False):
        self.pr_res, self.checks_res, self.comments_res, self.boom, self.calls = pr, checks, comments, boom, []

    def pr(self, n):
        self.calls.append(("pr", n))
        if self.boom:
            raise RuntimeError("no dume")
        return self.pr_res

    def checks(self, sha):
        self.calls.append(("checks", sha))
        return self.checks_res

    def comments(self, n):
        self.calls.append(("comments", n))
        return self.comments_res

    def open_prs(self):
        self.calls.append(("open",))
        return {"status": "done", "detail": [{"number": 7}]}

    def merge(self, *a):       # a write op would be here: it is never called
        raise AssertionError("write op called")


def at(h, m=0):
    return lambda: datetime.datetime(2026, 12, 1, h, m, tzinfo=datetime.timezone.utc)


ROWS = {"1881": {"stage": 3, "stage_numbering": 2, "pr": 7}}


def run(args, client, now=at(10), rows=None, **kw):
    lines = []
    args = args if any(x.startswith("--repo") for x in args) else args + ["--repo", "code"]      # row 2176: --repo is required
    rc = c.main(args, client=client, now=now, out=lines.append, rows=lambda: ROWS if rows is None else rows, **kw)
    return rc, lines


class Collect(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def files(self):
        return sorted(os.listdir(self.d))

    def test_ap4_dry_by_default_writes_nothing_and_only_reads(self):
        fk = Fake()
        rc, lines = run(["--prs", "7", "--out-dir", self.d], fk)
        self.assertEqual((rc, self.files()), (0, []))
        self.assertIn("dry run, nothing written", lines[0])
        self.assertEqual(json.loads(lines[1])["1881"]["head_sha"], H)
        self.assertEqual([x[0] for x in fk.calls], ["pr", "checks", "comments"])
        rc, _ = run(["--prs", "7", "--out-dir", os.path.join(self.d, "new")], fk)
        self.assertFalse(os.path.exists(os.path.join(self.d, "new")))     # dry: not even the folder

    def test_ap4_real_client_only_builds_read_commands(self):
        seen = []

        class R:
            returncode, stdout = 0, '{"status": "done", "detail": {}}'
        cl = c.DumeClient(run=lambda cmd, **kw: seen.append(cmd) or R())
        cl.pr(7), cl.checks(H), cl.comments(7), cl.open_prs()
        self.assertEqual([" ".join(x[1:3]) for x in seen], ["pr get", "commit checks", "comments list", "pr list"])
        self.assertTrue(all(os.path.basename(x[0]) == "dume" for x in seen))
        self.assertTrue(all(" ".join(x[1:3]) in c.READ_OPS for x in seen))
        with self.assertRaises(AssertionError):
            cl._call(["pr", "merge", "7"])

        class Q:
            returncode, stdout = 3, "QUEUED key=x"
        self.assertEqual(c.DumeClient(run=lambda cmd, **kw: Q()).pr(7)["status"], "queued")

    def test_write_makes_the_named_file(self):
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake())
        self.assertEqual((rc, self.files()), (0, ["1881-%s.json" % H[:8]]))
        f = json.load(open(os.path.join(self.d, self.files()[0])))
        self.assertEqual(list(f), ["1881"])      # {ticket: facts}
        f = f["1881"]
        self.assertEqual((f["ticket"], f["read_at"]), ("1881", "2026-12-01T10:00:00Z"))
        self.assertEqual(run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(11))[0], 0)     # same head: replaced

    def test_ap2_stale_head_refused_never_overwrites_a_newer_head(self):
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(12))
        old = copy.deepcopy(PR)
        old["detail"]["pr"]["head_sha"] = H2
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(pr=old), now=at(10))
        self.assertEqual(rc, 1)
        self.assertIn("REFUSED", lines[0])
        self.assertEqual(self.files(), ["1881-%s.json" % H[:8]])
        self.assertEqual(json.load(open(os.path.join(self.d, self.files()[0])))["1881"]["read_at"], "2026-12-01T12:00:00Z")
        rc, _ = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(pr=old), now=at(13))     # a later read of another head is newer
        self.assertEqual((rc, len(self.files())), (0, 2))
        open(os.path.join(self.d, "1881-deadbeef.json"), "w").write("{broken")
        self.assertEqual(run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(14))[0], 1)   # unreadable neighbour: refused

    def test_ap2_failed_write_leaves_no_partial_file_and_keeps_the_old_one(self):
        def boom(a, b):
            raise OSError("disk")
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), replace=boom)
        self.assertEqual((rc, self.files()), (1, []))
        self.assertIn("not written", lines[0])
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(10))
        before = open(os.path.join(self.d, self.files()[0])).read()
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(11), replace=boom)
        self.assertEqual((len(self.files()), open(os.path.join(self.d, self.files()[0])).read()), (1, before))

    def test_ap2_temp_is_in_the_same_dir_then_replaced(self):
        seen = []
        c.write_atomic(os.path.join(self.d, "x.json"), "{}", replace=lambda a, b: seen.append((a, b)) or os.replace(a, b))
        self.assertEqual(os.path.dirname(seen[0][0]), self.d)
        self.assertNotEqual(seen[0][0], seen[0][1])
        self.assertEqual(self.files(), ["x.json"])

    def test_ap3_rate_limited_read_marks_the_key_and_still_writes(self):
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(checks=LIMITED, comments=None))
        self.assertEqual(rc, 0)
        self.assertIn("not checked: approvals.read_approve_head", lines[0])
        f = json.load(open(os.path.join(self.d, self.files()[0])))["1881"]
        self.assertEqual((f["checks"], f["reads"], f["approvals"]["tests"]), ("not checked",) * 3)

    def test_ap3_pr_read_failed_or_raising_is_listed_not_written(self):
        for fk in (Fake(pr=LIMITED), Fake(boom=True)):
            rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], fk)
            self.assertEqual((rc, self.files()), (1, []))
            self.assertIn("NOT CHECKED", lines[0])

    def test_open_lists_prs_and_bad_usage_exits_2(self):
        fk = Fake()
        self.assertEqual(run(["--open", "--out-dir", self.d], fk)[0], 0)
        self.assertEqual(fk.calls[0], ("open",))

        class NoList(Fake):
            def open_prs(self):
                return LIMITED
        self.assertEqual(run(["--open", "--out-dir", self.d], NoList())[0], 2)
        self.assertEqual(run(["--out-dir", self.d], Fake())[0], 2)
        self.assertEqual(run(["--prs", "7", "--open"], Fake())[0], 2)

    def test_default_out_dir_is_expanded_at_run_time(self):
        self.assertTrue(c.DEFAULT_DIR.startswith("~"))
        old = os.environ.get("HOME")
        os.environ["HOME"] = self.d
        try:
            run(["--prs", "7", "--write"], Fake())
        finally:
            os.environ["HOME"] = old
        self.assertEqual(os.listdir(os.path.join(self.d, "wo", "state", "gh-facts")), ["1881-%s.json" % H[:8]])

    # ---- row 1881 rework: shape, KV tickets, pages, checks sha
    def test_file_is_ticket_keyed_and_keeps_the_sub_keys(self):
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake())
        f = json.load(open(os.path.join(self.d, self.files()[0])))
        self.assertEqual(list(f), ["1881"])
        self.assertEqual(sorted(k for k in ("gh_state", "merge", "approvals") if k in f["1881"]), ["approvals", "gh_state", "merge"])

    def test_old_flat_file_counts_as_not_readable_and_refuses(self):
        flat = {"ticket": "1881", "head_sha": H2, "head8": H2[:8], "read_at": "2026-12-01T01:00:00Z"}
        json.dump(flat, open(os.path.join(self.d, "1881-%s.json" % H2[:8]), "w"))
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(12))
        self.assertEqual((rc, self.files()), (1, ["1881-%s.json" % H2[:8]]))
        self.assertIn("REFUSED", lines[0])
        self.assertIn("not readable", lines[0])

    def test_ticket_comes_from_the_kv_row_not_the_title(self):
        pr = copy.deepcopy(PR)
        pr["detail"]["pr"]["title"] = "Row 1881: collector"
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(pr=pr), rows={"2000": {"stage": 3, "stage_numbering": 2, "pr": 7}})
        self.assertEqual((rc, self.files()), (1, []))
        self.assertEqual(lines, ["PR 7: NOT CHECKED: the PR read through dume is a clark PR with another Row, bifrost-2.0 PRs are not readable through dume (title says Row 1881, KV row says 2000)"])
        nt = copy.deepcopy(PR)
        nt["detail"]["pr"]["title"] = "Fix things"
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(pr=nt))
        self.assertEqual((rc, self.files()), (1, []))
        self.assertEqual(lines, ["PR 7: NOT CHECKED: no 'Row N' in the PR title to cross-check KV ticket 1881"])

    def test_pr_without_kv_row_or_outside_stage_2_to_6_is_listed_not_written_and_not_read(self):
        for rows, want in (({}, "PR 7: NOT CHECKED: no KV row has this PR"),
                           ({"1881": {"stage": 0, "stage_numbering": 2, "pr": 7}}, "PR 7: NOT CHECKED: KV row 1881 is at KV stage 0, not 2 to 6"),
                           ({"1881": {"stage": 1, "stage_numbering": 2, "pr": 7}}, "PR 7: NOT CHECKED: KV row 1881 is at KV stage 1, not 2 to 6"),
                           ({"1881": {"stage": 3, "stage_numbering": 2, "pr": 7}, "1882": {"stage": 3, "stage_numbering": 2, "pr": "7"}}, "PR 7: NOT CHECKED: 2 KV rows have this PR (1881, 1882)"),
                           ({"1881": {"stage": 99, "stage_numbering": 2, "pr": 7}}, None)):
            fk = Fake()
            rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], fk, rows=rows)
            self.assertEqual((rc, self.files(), fk.calls), (1, [], []))
            self.assertEqual(len(lines), 1)
            if want:
                self.assertEqual(lines[0], want)
            else:
                self.assertTrue(lines[0].startswith("PR 7: NOT CHECKED: ticket 1881: KV stage 99"))

    def test_kv_stage_numbers_2_to_6_are_the_kv_numbers(self):
        for st, sub, num in ((2, None, 2), (3, "qa", 2), (4, "ready_to_merge", 2), (4, "rework", 2), (5, None, 1), (6, None, 1)):
            d = tempfile.mkdtemp()
            rc, _ = run(["--prs", "7", "--out-dir", d, "--write"], Fake(), rows={"1881": {"stage": st, "stage_numbering": num, "sub_state": sub, "pr": 7}})
            self.assertEqual((st, rc, len(os.listdir(d))), (st, 0, 1) if num == 2 else (st, 1, 0))   # a row without stage_numbering 2 is refused (Jarvis ruling for Alan, row 2104)

    def test_rows_not_read_exits_2(self):
        def bad():
            raise RuntimeError("kv down")
        lines = []
        self.assertEqual(c.main(["--prs", "7", "--out-dir", self.d, "--repo", "code"], client=Fake(), now=at(10), out=lines.append, rows=bad), 2)
        self.assertEqual(self.files(), [])

    def test_checks_are_requested_for_the_pr_head_sha(self):
        fk = Fake()
        run(["--prs", "7", "--out-dir", self.d], fk)
        self.assertIn(("checks", H), fk.calls)
        other = copy.deepcopy(PR)
        other["detail"]["pr"]["head_sha"] = H2
        fk = Fake(pr=other)
        run(["--prs", "7", "--out-dir", self.d], fk)
        self.assertEqual([x for x in fk.calls if x[0] == "checks"], [("checks", H2)])

    def test_pages_signs_make_the_key_not_checked(self):
        runs = [{"name": "n%d" % i, "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:00:00Z"} for i in range(30)]
        cases = [dict(OLD_CHECKS, next="https://x/page2"),
                 {"status": "done", "detail": dict(OLD_CHECKS["detail"], truncated=True)},
                 {"status": "done", "detail": dict(OLD_CHECKS["detail"], total_count=99)},
                 {"status": "done", "detail": {"check_runs": runs, "statuses": []}}]       # equals the per-page limit
        for ck in cases:
            rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(checks=ck))
            f = json.load(open(os.path.join(self.d, self.files()[0])))["1881"]
            self.assertEqual((f["checks"], f["approvals"]["tests"]), ("not checked",) * 2)
            self.assertIn("checks", f["not_checked"])
        full = {"status": "done", "detail": {"comments": [{"body": "x", "created_at": "2026-12-01T08:00:00Z"}] * 100}}
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(comments=full), now=at(11))
        self.assertEqual(json.load(open(os.path.join(self.d, self.files()[0])))["1881"]["reads"], "not checked")

    def test_open_list_with_pages_sign_is_not_read(self):
        class Paged(Fake):
            def open_prs(self):
                return {"status": "done", "detail": {"prs": [{"number": 7}], "next_page": 2}}

        class Full(Fake):
            def open_prs(self):
                return {"status": "done", "detail": [{"number": i} for i in range(30)]}
        self.assertEqual(run(["--open", "--out-dir", self.d], Paged())[0], 2)
        self.assertEqual(run(["--open", "--out-dir", self.d], Full())[0], 2)

    # ---- row 1881 real-layout rework
    def test_real_sample_read_prints_the_why_and_asks_checks_for_the_real_head(self):
        fk = Fake(pr=REAL_PRGET, checks=REAL_CHECKS, comments=dict(REAL_COMMENTS, detail=dict(REAL_COMMENTS["detail"], count=4)))
        rc, lines = run(["--prs", "2722", "--out-dir", self.d], fk, rows={"1743": {"stage": 3, "stage_numbering": 2, "pr": 2722}})
        self.assertEqual(rc, 0)
        self.assertEqual(fk.calls[1], ("checks", REAL_PRGET["detail"]["pr"]["head_sha"]))
        self.assertIn("not checked: approvals.read_approve_head, approvals.scan, approvals.tests, pr_author (the PR read does not give the whole body (body_len 1819, head 0): built_by is missing), reads (only the last 3 of 4 comments were read)", lines[0])

    def test_pr_without_detail_pr_head_sha_is_not_read(self):
        bad = copy.deepcopy(REAL_PRGET)
        del bad["detail"]["pr"]["head_sha"]
        fk = Fake(pr=bad)
        rc, lines = run(["--prs", "2722", "--out-dir", self.d], fk, rows={"1743": {"stage": 3, "stage_numbering": 2, "pr": 2722}})
        self.assertEqual((rc, lines, [x[0] for x in fk.calls]), (1, ["PR 2722: NOT CHECKED: the PR was not read (no head sha)"], ["pr", "comments"]))

    def test_clark_pr_with_another_row_is_the_dume_repo_guard(self):
        rc, lines = run(["--prs", "614", "--out-dir", self.d, "--write"], Fake(pr=REAL_PRGET, checks=REAL_CHECKS, comments=REAL_COMMENTS), rows={"1500": {"stage": 3, "stage_numbering": 2, "pr": 614}})
        self.assertEqual((rc, self.files(), len(lines)), (1, [], 1))
        self.assertIn("the PR read through dume is a clark PR with another Row, bifrost-2.0 PRs are not readable through dume", lines[0])

    def test_real_client_asks_checks_in_repo_code(self):
        seen = []

        class R:
            returncode, stdout = 0, '{"status": "done", "detail": {}}'
        with mock.patch.object(c, "dume_bin", return_value="/pinned/dume"):      # 2297: dume_bin() finds a real dume on any box that has one (the tower has ~/bin/dume)
            c.DumeClient(run=lambda cmd, **kw: seen.append(cmd) or R()).checks(H)
        self.assertEqual(seen[0][:6], ["/pinned/dume", "commit", "checks", H, "--repo", "code"])

    def test_real_open_list_must_be_complete_and_not_cut(self):
        class L(Fake):
            def __init__(self, res):
                Fake.__init__(self)
                self.res = res

            def open_prs(self):
                return self.res
        self.assertEqual(c._numbers(REAL_PRLIST), [2723, 2722])
        for key, val in (("complete", False), ("complete", None), ("result_rows_cut", True), ("result_rows_cut", None), ("count", 3)):
            bad = copy.deepcopy(REAL_PRLIST)
            bad["detail"][key] = val
            with self.assertRaises(ValueError, msg=(key, val)):
                c._numbers(bad)
            self.assertEqual(run(["--open", "--out-dir", self.d], L(bad))[0], 2)
        self.assertEqual(run(["--open", "--out-dir", self.d], L(REAL_PRLIST))[0], 1)      # complete list read; both PRs have no KV row


BF = "insyncalan/bifrost-2.0"


class RepoOption(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def _cmds(self, **kw):
        seen = []

        class R:
            returncode, stdout = 0, '{"status": "done", "detail": {}}'
        cl = c.DumeClient(run=lambda cmd, **k: seen.append(cmd) or R(), **kw)
        cl.pr(7), cl.checks(H), cl.comments(7), cl.open_prs()
        return seen

    def test_every_read_carries_the_asked_repo(self):
        seen = self._cmds(repo=BF)
        self.assertEqual(len(seen), 4)
        for x in seen:
            self.assertEqual(x[x.index("--repo") + 1], BF)
            self.assertEqual(x.count("--repo"), 1)

    def test_every_read_defaults_to_code(self):
        for x in self._cmds():
            self.assertEqual(x[x.index("--repo") + 1], "code")

    def test_main_builds_the_client_with_the_repo(self):
        built = []
        orig = c.DumeClient
        c.DumeClient = lambda **kw: built.append(kw) or Fake()
        try:
            run(["--prs", "7", "--out-dir", self.d, "--repo", BF], None)
            run(["--prs", "7", "--out-dir", self.d], None)
        finally:
            c.DumeClient = orig
        self.assertEqual(built, [{"repo": BF}, {"repo": "code"}])

    def test_facts_name_the_bifrost_repo(self):
        bpr = copy.deepcopy(PR)
        bpr["detail"]["pr"]["base"] = {"repo": {"full_name": BF}}      # row 2176: the PR's own base repo must be the repo asked
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write", "--repo", BF], Fake(pr=bpr))
        self.assertEqual(rc, 0)
        f = json.load(open(os.path.join(self.d, os.listdir(self.d)[0])))["1881"]
        self.assertEqual((f["repo"], f["gh_state"]["repo"]), (BF, BF))

    def test_bifrost_run_maps_engine_and_clark_run_does_not(self):
        pr = copy.deepcopy(PR)
        for k in ("merged", "merged_at", "merge_commit_sha"):
            pr["detail"]["pr"].pop(k)
        pr["detail"]["pr"]["state"] = "open"
        chk = {"status": "done", "detail": {"sha": H, "check_total": 1, "pages": 1, "complete": True, "status_total": 0, "statuses_complete": True,
                                            "check_runs": [{"name": "engine", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:00:00Z"}], "statuses": []}}
        got = {}
        for repo, d in ((BF, tempfile.mkdtemp()), ("code", tempfile.mkdtemp())):
            pr["detail"]["pr"]["base"] = {"repo": {"full_name": BF if repo == BF else "insyncalan/clark"}}      # row 2176: base repo of the PR = the repo asked
            rc, lines = run(["--prs", "7", "--out-dir", d, "--write", "--repo", repo], Fake(pr=pr, checks=chk))
            got[repo] = json.load(open(os.path.join(d, os.listdir(d)[0])))["1881"]
        self.assertEqual((got[BF]["approvals"]["tests"], got[BF]["approvals"]["scan"]), ("pass", "not checked"))
        self.assertEqual(got[BF]["not_checked_why"]["approvals.scan"], "no Scan check run on this commit (bifrost has only: engine)")
        self.assertEqual(got["code"]["approvals"]["tests"], "not checked")

    def test_facts_of_default_name_the_clark_repo(self):
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake())
        f = json.load(open(os.path.join(self.d, os.listdir(self.d)[0])))["1881"]
        self.assertEqual((f["repo"], f["gh_state"]["repo"]), ("insyncalan/clark", "insyncalan/clark"))

    def test_default_argv_is_pinned(self):
        with mock.patch.object(c, "dume_bin", return_value="/pinned/dume"):      # 2297: pinned path, not the dume of the box the test runs on
            got = self._cmds()
        self.assertEqual(got, [
            ["/pinned/dume", "pr", "get", "7", "--repo", "code", "--json"],
            ["/pinned/dume", "commit", "checks", H, "--repo", "code", "--json"],
            ["/pinned/dume", "comments", "list", "7", "--repo", "code", "--json"],
            ["/pinned/dume", "pr", "list", "--state", "open", "--repo", "code", "--json"]])

    def test_repo_is_one_argv_element(self):
        for x in self._cmds(repo=BF):
            self.assertIn(BF, x)
            self.assertEqual(x.index(BF), x.index("--repo") + 1)

    def test_repo_refused_forms_exit_2_plain_message(self):
        import contextlib
        import io
        msg = "NOT CHECKED: --repo must be a repo name such as code or insyncalan/bifrost-2.0"
        for bad in ("-x", "a b", "a;b", "../x", "", "--repo", "a..b", "a/b/c", "$(x)", "a\nb", "/x", "code\n", "a/b\n", "./x", ".", "a/-b", "a/.", "x" * 101):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                c.main(["--prs", "7", "--out-dir", self.d, "--repo=" + bad], client=Fake(), rows=lambda: ROWS)
            self.assertEqual((cm.exception.code, err.getvalue()), (2, msg + "\n"), bad)
        err = io.StringIO()      # missing value
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            c.main(["--prs", "7", "--repo"], client=Fake(), rows=lambda: ROWS)
        self.assertEqual((cm.exception.code, err.getvalue()), (2, msg + "\n"))

    def test_repo_accepted_forms(self):
        for ok in ("code", BF, "a.b_c-d"):
            self.assertEqual(c.repo_arg(ok), ok)

    def test_guard_wording_split(self):
        args = dict(rows={"1500": {"stage": 3, "stage_numbering": 2, "pr": 614}})
        fk = lambda: Fake(pr=REAL_PRGET, checks=REAL_CHECKS, comments=REAL_COMMENTS)
        rc, lines = run(["--prs", "614", "--out-dir", self.d], fk(), **args)
        self.assertIn("is a clark PR with another Row", lines[0])
        rc, lines = run(["--prs", "614", "--out-dir", self.d, "--repo", BF], fk(), **args)
        self.assertEqual((rc, lines), (1, ["PR 614: NOT CHECKED: PR title says Row 1743, KV row says 1500"]))


class RoundTrip(unittest.TestCase):
    """The file the collector writes is read by tools/live_gates_write.py (PR 623, on main)."""

    def test_collector_file_feeds_live_gates_write(self):
        import live_gates_write as lgw
        from bifrost import live_gates
        d = tempfile.mkdtemp()
        pr = copy.deepcopy(PR)
        pr["detail"]["pr"].update(merged=False, merged_at=None, merge_commit_sha=None, state="open")
        rc, _ = run(["--prs", "7", "--out-dir", d, "--write"], Fake(pr=pr))
        self.assertEqual(rc, 0)
        facts = json.load(open(os.path.join(d, os.listdir(d)[0])))
        self.assertEqual(list(facts), ["1881"])

        class KV:
            def get(self, t):
                return ({"stage": 3, "stage_numbering": 2, "pr": 7, "owner": "owner1"}, 5) if t == "1881" else None
        out, rc = lgw.lines(KV(), facts, apply=False)
        self.assertEqual(rc, 0)
        self.assertTrue(out[0].startswith("1881: would write live_gates"), out)
        r = live_gates.write_live_gates(KV(), "1881", facts["1881"], by="t", cmd="t", reason="t")
        self.assertTrue(r["changed"] and not r["refused"])
        self.assertEqual((r["new"]["live_gates"]["pr"], r["new"]["live_gates"]["head_sha"]), (7, H))
        self.assertEqual(r["new"]["live_gates"]["gates"]["ci"], "pass")
        flat, _ = lgw.lines(KV(), {"1881": {"ticket": "1881"}}, apply=False)      # a facts dict without the PR is not a gate pass
        self.assertNotIn("would write live_gates ci_scan=pass", flat[0])


class RetractEndToEnd(unittest.TestCase):
    """Facts file made by gh_facts_collect.main through a fake client, then read_tick (tools) on it: the RETRACTED comment must reach the facts file and the tick."""
    H8 = H[:8]

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(self.cleanup)
        import kvfake_merge
        import read_tick as tick
        self.kvfake, self.tick = kvfake_merge, tick

    def cleanup(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def com(self, i, login, body, t):
        return {"id": i, "user": {"login": login}, "body": body, "created_at": "2026-12-01T%s:00Z" % t}

    def collect(self, items):
        res = {"status": "done", "detail": {"issue": 7, "count": len(items), "pages": 1, "complete": True, "store": "comments.clark.7", "last": items}}
        self.ticks = getattr(self, "ticks", 0) + 1      # row 2176: a same-head file is refused unless this read is later, so each collect is one minute later
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(comments=res), now=at(10, self.ticks))
        self.assertEqual(rc, 0, lines)
        return os.path.join(self.d, "1881-%s.json" % self.H8)

    def kvl(self, **kw):
        k = self.kvfake.kvl({"1881": dict({"stage": 4, "stage_numbering": 2, "pr": 7, "owner": "Owner-x", "gh_state": {"head_sha": H}}, **kw)})
        self.addCleanup(k.loop.close)
        return k

    def h_changes(self):
        return self.com(1, "login-h", "READ 7 %s CHANGES (Reader-H, no)" % self.H8, "08:00")

    def r_approve(self):
        return self.com(2, "Reader-R", "READ 7 %s APPROVE (Reader-R, ok)" % self.H8, "08:10")

    def r_retract(self):
        return self.com(3, "Reader-R", "READ 7 %s RETRACTED (Reader-R, took it back)" % self.H8, "08:20")

    def test_the_retracted_comment_reaches_the_facts_file_with_its_fields(self):
        p = self.collect([self.h_changes(), self.r_approve(), self.r_retract(), self.com(4, "x", "READ 7 %s RETRACTED" % self.H8, "08:30"),
                          self.com(5, "x", "READ 8 %s RETRACTED (Reader-R)" % self.H8, "08:31"), self.com(6, "x", "just talk", "08:32")])
        reads = json.load(open(p))["1881"]["reads"]
        self.assertEqual([r["id"] for r in reads], [1, 2, 3, 4])      # a RETRACTED of this PR is kept, another PR's and talk are not
        self.assertEqual(reads[2], self.r_retract())

    def test_changes_approve_retracted_through_main_stores_the_changes_rc_0(self):
        p = self.collect([self.h_changes(), self.r_approve(), self.r_retract()])
        k = self.kvl()
        out, rc = self.tick.run(k, [p], apply=True)
        self.assertEqual(rc, 0, out)
        rr = k.bucket.row("1881")["read_record"]
        self.assertEqual((rr["verdict"], rr["by"]), ("CHANGES", "Reader-H"))

    def test_two_ticks_the_stored_approve_is_replaced_by_the_changes_after_the_retraction(self):
        k = self.kvl()
        p = self.collect([self.h_changes(), self.r_approve()])
        out, rc = self.tick.run(k, [p], apply=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("1881")["read_record"]["verdict"], "APPROVE")      # tick 1: the newest read is R's APPROVE
        p = self.collect([self.h_changes(), self.r_approve(), self.r_retract()])
        out, rc = self.tick.run(k, [p], apply=True)
        self.assertEqual(rc, 0, out)
        rr = k.bucket.row("1881")["read_record"]
        self.assertEqual((rr["verdict"], rr["by"]), ("CHANGES", "Reader-H"))
        self.assertEqual(sorted(rr), ["at", "by", "commenter", "head", "sha8", "verdict"])      # same shape as ever

    def test_the_replace_is_refused_for_a_stored_record_that_is_not_the_retracted_one(self):
        other = self.com(9, "login-c", "READ 7 %s APPROVE (Reader-C, ok)" % self.H8, "08:15")      # newer than the CHANGES, not retracted
        k = self.kvl()
        p = self.collect([self.h_changes(), self.r_approve(), other])
        self.tick.run(k, [p], apply=True)
        stored = dict(k.bucket.row("1881")["read_record"])
        self.assertEqual(stored["by"], "Reader-C")
        p = self.collect([self.h_changes(), self.r_approve(), other, self.r_retract()])
        out, rc = self.tick.run(k, [p], apply=True)
        self.assertEqual((rc, k.bucket.row("1881")["read_record"]), (0, stored), out)      # C's newer APPROVE stays

    def test_no_survivor_and_stored_is_the_retracted_approve_writes_a_changes_by_the_retracter_rc_0(self):
        k = self.kvl()
        self.tick.run(k, [self.collect([self.r_approve()])], apply=True)
        before = k.bucket.row("1881")["read_record"]
        self.assertEqual((before["by"], before["verdict"]), ("Reader-R", "APPROVE"))
        out, rc = self.tick.run(k, [self.collect([self.r_approve(), self.r_retract()])], apply=True)
        rr = k.bucket.row("1881")["read_record"]
        self.assertEqual((rc, rr["verdict"], rr["by"], rr["commenter"]), (0, "CHANGES", "Reader-R", "Reader-R"), out)
        self.assertGreater(rr["at"], before["at"])
        self.assertTrue(any("retracted: APPROVE of Reader-R replaced by a CHANGES record by Reader-R (retraction comment 3)" in x for x in out), out)

    def test_no_survivor_and_stored_is_another_readers_record_writes_nothing_rc_2(self):
        k = self.kvl()
        self.tick.run(k, [self.collect([self.com(9, "login-c", "READ 7 %s APPROVE (Reader-C, ok)" % self.H8, "08:30")])], apply=True)
        before = k.bucket.row("1881")["read_record"]
        out, rc = self.tick.run(k, [self.collect([self.r_approve(), self.r_retract()])], apply=True)
        self.assertEqual((rc, k.bucket.row("1881")["read_record"]), (2, before), out)

    def test_survivors_that_are_only_other_readers_approves_replace_with_the_newest(self):
        a1 = self.com(7, "login-c", "READ 7 %s APPROVE (Reader-C, ok)" % self.H8, "08:05")
        a2 = self.com(8, "login-d", "READ 7 %s APPROVE (Reader-D, ok)" % self.H8, "08:07")
        k = self.kvl()
        self.tick.run(k, [self.collect([a1, a2, self.r_approve()])], apply=True)
        self.assertEqual(k.bucket.row("1881")["read_record"]["by"], "Reader-R")
        out, rc = self.tick.run(k, [self.collect([a1, a2, self.r_approve(), self.r_retract()])], apply=True)
        self.assertEqual((rc, k.bucket.row("1881")["read_record"]["by"]), (0, "Reader-D"), out)

    def test_stuck_retracted_approve_with_a_rejected_read_line_becomes_changes_and_the_qa_read_is_not_pass(self):
        from bifrost import qa_reads, read_tick as bt
        for why, body in (("repost marker", "READ 7 %s APPROVE (repost)"), ("no reader name", "READ 7 %s APPROVE"), ("name with a space", "READ 7 %s APPROVE (Reader X, ok)")):
            k = self.kvl()
            self.tick.run(k, [self.collect([self.r_approve()])], apply=True)
            self.assertEqual(k.bucket.row("1881")["read_record"]["verdict"], "APPROVE")
            bad = self.com(4, "login-x", body % self.H8, "08:15")
            items = [self.r_approve(), bad, self.r_retract()]
            for n in (2, 3, 4):
                out, rc = self.tick.run(k, [self.collect(items)], apply=True)
                rr = k.bucket.row("1881")["read_record"]
                self.assertEqual((rr["verdict"], rr["by"]), ("CHANGES", "Reader-R"), (why, n, out))
                self.assertEqual(len(k.bucket.updates), 2, (why, n, out))      # tick 1 + tick 2 only: ticks 3 and 4 write nothing
            line = qa_reads.read_line("1881", H, bt.qa_reads_of(k.bucket.row("1881")), "Builder")["line"]
            self.assertNotEqual(line["result"], "pass", why)


if __name__ == "__main__":
    unittest.main()
