"""A row that already has its open PR gets gh_state.head_sha (the exit tick reads it, tools/exit_tick_kv.py:69) from pr_link: once per head, nothing when the head is recorded, the first-link path unchanged.
Made-up rows and PR lists, a fake KV bucket; no network, no live KV."""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)
import kvfake_merge as fk  # noqa: E402

H1, H2 = "a" * 40, "b" * 40


def row(**k):
    return dict(dict(row=9201, stage=2, stage_numbering=2, title="t", owner="o", pr=None), **k)


def pr(n, ref, sha=None):
    p = {"number": n, "title": "x", "head": {"ref": ref}}
    if sha:
        p["head"]["sha"] = sha
    return p


def run(kvl, prs, apply=True):
    import pr_link
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = pr_link.main(["--prs", "/nonexistent"] + (["--apply"] if apply else []), kvl=kvl, prs=prs)
    return rc, out.getvalue().splitlines(), err.getvalue()


class Heads(unittest.TestCase):
    def test_linked_row_without_gh_state_gets_one_write(self):
        k = fk.kvl({"9201": row(pr=77)})
        rc, out, err = run(k, [pr(77, "row-9201", H1)])
        self.assertEqual(rc, 0, err)
        g = k.bucket.row("9201")["gh_state"]
        self.assertEqual((g["pr"], g["head_sha"], g["repo"]), (77, H1, "insyncalan/bifrost-2.0"))
        self.assertEqual(len(k.bucket.updates), 1)
        self.assertIn("RECORDED head row 9201 PR 77 aaaaaaaa", out)

    def test_dry_run_writes_nothing(self):
        k = fk.kvl({"9201": row(pr=77)})
        rc, out, err = run(k, [pr(77, "row-9201", H1)], apply=False)
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertIn("WOULD RECORD head row 9201 PR 77 aaaaaaaa", out)

    def test_same_head_writes_nothing(self):
        k = fk.kvl({"9201": row(pr=77, gh_state={"pr": 77, "head_sha": H1, "repo": "insyncalan/bifrost-2.0"})})
        rc, out, err = run(k, [pr(77, "row-9201", H1)])
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertFalse([x for x in out if "RECORD" in x], out)

    def test_stale_list_does_not_overwrite_a_newer_head_and_keeps_checks(self):
        ck = {"runs": [["Tests passed", "success", 1]]}
        g0 = {"pr": 77, "head_sha": H2, "repo": "insyncalan/bifrost-2.0", "checks": ck}
        k = fk.kvl({"9201": row(pr=77, gh_state=dict(g0))})
        rc, out, err = run(k, [pr(77, "row-9201", H1)])
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertEqual(k.bucket.row("9201")["gh_state"], g0)

    def test_provably_newer_list_replaces_the_head(self):
        g0 = {"pr": 77, "head_sha": H2, "repo": "insyncalan/bifrost-2.0", "head_time": "2026-12-01T10:00:00Z"}
        k = fk.kvl({"9201": row(pr=77, gh_state=g0)})
        p = pr(77, "row-9201", H1)
        p["updated_at"] = "2026-12-02T10:00:00Z"
        run(k, [p])
        self.assertEqual(k.bucket.row("9201")["gh_state"]["head_sha"], H1)

    def test_row_with_no_head_still_gets_one(self):
        k = fk.kvl({"9201": row(pr=77, gh_state={"pr": 77, "repo": "insyncalan/bifrost-2.0"})})
        run(k, [pr(77, "row-9201", H1)])
        self.assertEqual(k.bucket.row("9201")["gh_state"]["head_sha"], H1)

    def test_second_run_after_the_write_writes_nothing(self):
        k = fk.kvl({"9201": row(pr=77)})
        run(k, [pr(77, "row-9201", H1)])
        run(k, [pr(77, "row-9201", H1)])
        self.assertEqual(len(k.bucket.updates), 1)

    def test_head_change_gets_one_write_and_drops_old_checks(self):
        old = {"pr": 77, "head_sha": H1, "repo": "insyncalan/bifrost-2.0", "head_time": "2026-12-01T10:00:00Z", "checks": {"runs": [["Tests passed", "success", 1]]}}
        k = fk.kvl({"9201": row(pr=77, gh_state=old)})
        p = pr(77, "row-9201", H2)
        p["updated_at"] = "2026-12-02T10:00:00Z"      # PR 1397: a head change is written only when provably newer
        rc, out, err = run(k, [p])
        self.assertEqual(rc, 0, err)
        g = k.bucket.row("9201")["gh_state"]
        self.assertEqual((g["head_sha"], "checks" in g), (H2, False))
        self.assertEqual(len(k.bucket.updates), 1)

    def test_list_without_a_head_sha_writes_nothing_and_says_so(self):
        k = fk.kvl({"9201": row(pr=77)})
        rc, out, err = run(k, [pr(77, "row-9201")])
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertIn("head not recorded", err)
        self.assertEqual(out, ["PR 77: not linked: row 9201 already has PR 77"])

    def test_pinned_row_and_other_stage_get_no_head(self):
        k = fk.kvl({"9201": row(pr=77, pin=True), "9202": row(row=9202, pr=78, stage=5)})
        rc, out, err = run(k, [pr(77, "row-9201", H1), pr(78, "row-9202", H1)])
        self.assertEqual((rc, k.bucket.updates), (0, []))

    def test_unlinked_row_is_linked_only_no_gh_state(self):
        k = fk.kvl({"9201": row()})
        rc, out, err = run(k, [pr(77, "row-9201", H1)])
        self.assertEqual(rc, 0, err)
        r = k.bucket.row("9201")
        self.assertEqual((r["pr"], "gh_state" in r, len(k.bucket.updates)), (77, False, 1))
        self.assertIn("LINKED row 9201 -> PR 77", out)


class Feed(unittest.TestCase):
    def test_feed_keeps_a_valid_head_sha_only(self):
        import pr_list_feed
        d = {"prs": [{"number": 1, "title": "t", "head_ref": "row-1", "head_sha": H1, "state": "open"},
                     {"number": 2, "title": "t", "head_ref": "row-2", "head_sha": "ZZ", "state": "open"}],
             "complete": True, "result_rows_cut": False, "count": 2}
        out = pr_list_feed.entries_of(d)
        self.assertEqual(out[0]["head"], {"ref": "row-1", "sha": H1})
        self.assertEqual(out[1]["head"], {"ref": "row-2"})


if __name__ == "__main__":
    unittest.main()
