"""P9b S7: the hourly script for Dum-E's box, SHADOW ONLY (Keeper stays on). Fixtures: a stub http, a temp ledger; no network, no token.
It reads GitHub and the board (GET and the one read-only GraphQL POST), runs the drift job, and writes every order to a shadow file; it never writes the board.
Run: cd engine && python3 -m unittest tests.test_p9b_hourly"""
import json
import os
import tempfile
import unittest

from bifrost import hourly

T0 = 1_795_000_000


class Http:
    """http(method, url, headers, data) -> (status, etag, body). Records every call."""
    def __init__(self, fail=()):
        self.calls, self.fail = [], fail

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url, headers.get("Authorization"), data))
        if any(f in url for f in self.fail):
            return 500, None, None
        if url.endswith("/graphql"):
            return 200, None, {"data": {"user": {"projectV2": {"items": {"nodes": [
                {"content": {"number": 1712, "title": "Row 1712 fix", "repository": {"nameWithOwner": "o/clark-plan"}}, "status": {"name": "3 Build"}, "release": {"name": "v1.4"}}]}}}}}
        if "/pulls?" in url:
            return 200, "p", []
        return 200, "e", []        # events: nothing


def cards(a, b):
    return [{"content": {"number": 1000 + i, "title": "no row id in this title %d" % i, "repository": {"nameWithOwner": "o/clark-plan"}, "repository_url": "https://api.github.com/repos/o/clark-plan"}, "status": {"name": "3 Build"}, "release": {"name": "v1.4"}} for i in range(a, b)]


class Paged(Http):
    """A board of 250 cards in pages of 100 (GraphQL cursor c1, c2); bad_page makes that page fail; the PR list has 100 on page 1 and 5 on page 2."""
    def __init__(self, bad_page=None, graphql_dead=False, rest_bad=None):
        super().__init__()
        self.bad, self.gdead, self.rest_bad = bad_page, graphql_dead, rest_bad

    def __call__(self, method, url, headers, data=None):
        if url.endswith("/graphql"):
            after = (data["variables"] or {}).get("after") if "after:$after" in data["query"] else None      # a query without the cursor always gets page 1, like GitHub
            page = {None: 0, "c1": 1, "c2": 2}[after]
            self.calls.append((method, url, headers.get("Authorization"), data))
            if page == self.bad or self.gdead:
                return 500, None, None
            nodes = cards(page * 100, min(250, page * 100 + 100))
            end = {0: "c1", 1: "c2", 2: None}[page]
            items = {"nodes": nodes}
            if "pageInfo" in data["query"]:      # it answers only what the query asks for
                items["pageInfo"] = {"hasNextPage": end is not None, "endCursor": end}
            return 200, None, {"data": {"user": {"projectV2": {"items": items}}}}
        if "/projectsV2/" in url:
            self.calls.append((method, url, headers.get("Authorization"), data))
            k = int(url.split("&page=")[1]) - 1
            if k == self.rest_bad:
                return 500, None, None
            return 200, None, [{"content": c["content"], "fields": [{"name": "Status", "value": {"name": "3 Build"}}, {"name": "Release", "value": {"name": "v1.4"}}]}
                               for c in cards(k * 100, min(250, k * 100 + 100))]
        if "/pulls?" in url:
            self.calls.append((method, url, headers.get("Authorization"), data))
            return 200, None, ([{"number": i, "state": "open", "labels": []} for i in range(100)] if url.endswith("&page=1") else [{"number": 100 + i, "state": "open", "labels": []} for i in range(5)])
        return super().__call__(method, url, headers, data)


class Transports(unittest.TestCase):
    def make(self, http):
        return hourly.Transport(http, "tok", ["o/r"], "o", 3, {}, project_token="ptok")

    def test_4_the_board_follows_every_page_and_a_failed_page_is_none_not_a_short_board(self):
        board = self.make(Paged()).board()
        self.assertEqual(len(board), 250)
        self.assertIsNone(self.make(Paged(bad_page=1, rest_bad=1)).board())                # GraphQL dies on page 2 and so does the REST failover
        self.assertIsNone(self.make(Paged(graphql_dead=True)).board())                     # REST failover: page 1 only (cursors come in the Link header, not read here): a full page is not the whole board

    def test_4b_the_graphql_query_text_asks_for_the_cursor_and_sends_it(self):
        q = hourly.QUERY
        for part in ("pageInfo", "hasNextPage", "endCursor", "$after:String", "after:$after"):
            self.assertIn(part, q)

    def test_4c_the_rest_failover_reads_a_short_board_in_one_page(self):
        class Small(Paged):
            def __call__(self, method, url, headers, data=None):
                if "/projectsV2/" in url:
                    return 200, None, [{"content": c["content"], "fields": [{"name": "Status", "value": {"name": "3 Build"}}]} for c in cards(0, 30)]
                return super().__call__(method, url, headers, data)
        t = self.make(Small(graphql_dead=True))
        self.assertEqual(len(t.board()), 30)

    def test_4g_the_rest_failover_with_exactly_100_cards_is_not_read_and_99_is_(self):
        def rest(n):
            class Exact(Paged):
                def __call__(self, method, url, headers, data=None):
                    if "/projectsV2/" in url:
                        return 200, None, [{"content": c["content"], "fields": [{"name": "Status", "value": {"name": "3 Build"}}]} for c in cards(0, n)]
                    return super().__call__(method, url, headers, data)
            return Exact(graphql_dead=True)
        self.assertIsNone(self.make(rest(100)).board())
        self.assertEqual(len(self.make(rest(99)).board()), 99)

    def test_4d_release_is_read_as_a_single_select_name_in_graphql_and_in_the_rest_failover(self):
        q = hourly.QUERY
        self.assertIn('release:fieldValueByName(name:"Release"){... on ProjectV2ItemFieldSingleSelectValue{name}}', q)      # project #3 Release is a single select (real read 27-11)
        self.assertNotIn("ProjectV2ItemFieldTextValue", q)
        self.assertEqual({c["release"] for c in self.make(Paged()).board().values()}, {"v1.4"})
        class Small(Paged):
            def __call__(self, method, url, headers, data=None):
                if "/projectsV2/" in url:
                    return 200, None, [{"content": c["content"], "fields": [{"name": "Status", "value": {"name": "3 Build"}}, {"name": "Release", "value": {"name": "v1.3.6"}}]} for c in cards(0, 30)]
                return super().__call__(method, url, headers, data)
        self.assertEqual({c["release"] for c in self.make(Small(graphql_dead=True)).board().values()}, {"v1.3.6"})      # the REST shape: value {"name": ...}
        self.assertEqual(hourly._select_name({"name": "v1.3.6"}), "v1.3.6")
        self.assertIsNone(hourly._select_name(None))

    def test_4e_a_card_that_is_not_an_issue_is_left_out_of_the_board_and_the_query_does_not_ask_for_pull_requests(self):
        class Mixed(Paged):
            def __call__(self, method, url, headers, data=None):
                if url.endswith("/graphql"):
                    return 200, None, {"data": {"user": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
                        {"content": {"number": 1712, "title": "t", "repository": {"nameWithOwner": "o/clark-plan"}}, "status": {"name": "3 Build"}, "release": {"name": "v1.4"}},
                        {"content": {}, "status": {"name": "0 Backlog"}, "release": None},              # a draft: the query matches no fragment
                        {"content": {"number": 88, "title": "a pr"} if "on PullRequest" in data["query"] else {}, "status": {"name": "3 Build"}, "release": None},      # a pull request: only a query that asks for PRs gets a number back
                        {"content": None, "status": None, "release": None}]}}}}}
                return super().__call__(method, url, headers, data)
        self.assertNotIn("PullRequest", hourly.QUERY)                                                    # a PR number could collide with an issue number (Jarvis 09:58)
        self.assertEqual(self.make(Mixed()).board(), {"1712": {"status": "3 Build", "release": "v1.4"}})

    def test_4f_only_clark_plan_issues_are_tickets_and_number_0_is_not(self):
        """Parker 27-11 (READ 35): an issue of another repo #N must not be keyed as clark-plan #N; a card numbered 0 is no ticket."""
        good = {"number": 1712, "title": "t", "repository": {"nameWithOwner": "o/clark-plan"}, "repository_url": "https://api.github.com/repos/o/clark-plan"}
        other = dict(good, number=1713, repository={"nameWithOwner": "o/clark"}, repository_url="https://api.github.com/repos/o/clark")
        norepo = {"number": 1714, "title": "t"}                                      # no repository answered: not a ticket (fail closed)
        zero = dict(good, number=0)

        class Foreign(Paged):
            def __call__(self, method, url, headers, data=None):
                cs = [good, other, norepo, zero]
                if url.endswith("/graphql") and self.gdead:
                    return 500, None, None                                                  # GraphQL down: the board comes from REST
                if url.endswith("/graphql"):
                    return 200, None, {"data": {"user": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [
                        {"content": c, "status": {"name": "3 Build"}, "release": {"name": "v1.4"}} for c in cs]}}}}}
                if "/projectsV2/" in url:
                    return 200, None, [{"content": c, "fields": [{"name": "Status", "value": {"name": "3 Build"}}, {"name": "Release", "value": {"name": "v1.4"}}]} for c in cs]
                return super().__call__(method, url, headers, data)
        want = {"1712": {"status": "3 Build", "release": "v1.4"}}
        self.assertEqual(self.make(Foreign()).board(), want)                                          # GraphQL
        self.assertEqual(self.make(Foreign(graphql_dead=True)).board(), want)                          # the REST failover (repository_url, docs shape: NOT CHECKED against a real answer)
        self.assertIn("repository{nameWithOwner}", hourly.QUERY)

    def test_5_the_open_pr_list_is_paged_and_a_full_last_events_page_is_not_checked(self):
        http = Paged()
        self.make(http).github_facts(T0 - 3600)
        self.assertTrue(any("/pulls?state=open&per_page=100&page=2" in u for m, u, a, d in http.calls))      # page 1 was full: page 2 is read


class Real(unittest.TestCase):
    def test_6_a_network_error_is_an_unread_answer_status_599_never_a_traceback(self):
        import urllib.error
        from unittest import mock
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("timed out")):
            self.assertEqual(hourly.urllib_http("GET", "https://api.github.com/x", {}), (599, None, None))


class Hourly(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p9b-h-")
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        self.ledger, self.drift, self.shadow, self.state = (os.path.join(d, n) for n in ("l.db", "drift.jsonl", "shadow.jsonl", "state.json"))
        self.argv = ["--ledger", self.ledger, "--drift-log", self.drift, "--shadow", self.shadow, "--state", self.state]
        self.env = {"BIFROST_GH_TOKEN": "tok-fixture"}

    def run_it(self, http, env=None, now=T0):
        return hourly.main(self.argv, http=http, env=self.env if env is None else env, now=lambda: now)

    def test_1_one_run_reads_only_and_writes_the_drift_log_and_the_shadow_file(self):
        http = Http()
        code = self.run_it(http)
        self.assertEqual(code, 0)
        self.assertTrue(all(m == "GET" or u.endswith("/graphql") for m, u, a, d in http.calls))     # the only POST is the read-only board query
        self.assertTrue(all(a == "Bearer tok-fixture" for m, u, a, d in http.calls))
        self.assertTrue(os.path.exists(self.shadow))                                                  # the shadow file exists (a run with no orders leaves it empty)
        self.assertNotIn("mutation", json.dumps([d for m, u, a, d in http.calls if d]))                # no GraphQL mutation is ever sent

    def test_2_no_token_is_not_checked_exit_2_and_nothing_is_called_or_written(self):
        http = Http()
        code = self.run_it(http, env={})
        self.assertEqual((code, http.calls), (2, []))
        self.assertFalse(os.path.exists(self.ledger) or os.path.exists(self.drift))

    def test_3_a_failed_github_and_board_read_is_a_not_checked_line_not_a_clean_hour(self):
        code = self.run_it(Http(fail=("/events", "/graphql", "/projectsV2")))
        self.assertEqual(code, 0)
        lines = [json.loads(l) for l in open(self.drift)]
        self.assertTrue(any(l.get("line", "").startswith("NOT CHECKED: the board") for l in lines))
        self.assertTrue(any(l.get("line", "").startswith("NOT CHECKED: GitHub") for l in lines))

    def keeper_file(self, rows, age=60):
        path = os.path.join(self.dir.name, "keeper.json")
        json.dump({"rows": [dict({"release": "1.4"}, **r) if isinstance(r, dict) else r for r in rows]}, open(path, "w"))      # a real release: a row without one is a backlog row the seed skips (known, not a diff)
        os.utime(path, (T0 - age, T0 - age))
        return path

    def drift_lines(self):
        return [json.loads(l) for l in open(self.drift)]

    def test_7_a_fresh_keeper_file_with_a_differing_stage_writes_a_shadow_diff_line_counted_by_kind(self):
        kf = self.keeper_file([{"row": 1712, "stage": 3}])
        self.argv += ["--keeper-rows", kf]
        self.assertEqual(self.run_it(Http()), 0)
        sh = [l for l in self.drift_lines() if l.get("kind") == "shadow"]
        self.assertEqual([(l["ticket"], l["shadow"], l["keeper"], l["explained"]) for l in sh], [("1712", None, "3", False)])
        self.assertIn("seeded", sh[0]["reason"])
        self.assertIn("not a replay", sh[0]["reason"])
        from bifrost import drift_job
        self.assertIn(("shadow", False, 1), drift_job.counts_by_kind(self.drift_lines()))

    def test_8_no_keeper_file_flag_or_a_missing_or_unreadable_file_is_not_checked_never_zero_diffs(self):
        bad = os.path.join(self.dir.name, "bad.json")
        open(bad, "w").write("{nope")
        os.utime(bad, (T0 - 60, T0 - 60))
        for extra in ([], ["--keeper-rows", os.path.join(self.dir.name, "none.json")], ["--keeper-rows", bad]):
            os.path.exists(self.drift) and os.remove(self.drift)
            self.run_it(Http(), now=T0) if not extra else hourly.main(self.argv + extra, http=Http(), env=self.env, now=lambda: T0)
            lines = self.drift_lines()
            self.assertTrue(any(l.get("line", "").startswith("NOT CHECKED: Keeper ledger") for l in lines), extra)
            self.assertFalse(any(l.get("kind") == "shadow" for l in lines))

    def test_9_a_keeper_file_older_than_2_hours_is_unread(self):
        kf = self.keeper_file([{"row": 1712, "stage": 3}], age=3 * 3600)
        self.argv += ["--keeper-rows", kf]
        self.run_it(Http())
        lines = self.drift_lines()
        self.assertTrue(any(l.get("line", "").startswith("NOT CHECKED: Keeper ledger") for l in lines))
        self.assertFalse(any(l.get("kind") == "shadow" for l in lines))

    def test_10_the_same_input_twice_gives_the_same_lines(self):
        kf = self.keeper_file([{"row": 1712, "stage": 3}])
        self.argv += ["--keeper-rows", kf]
        self.run_it(Http())
        first = open(self.drift).read()
        self.run_it(Http())
        self.assertEqual(open(self.drift).read(), first)


class KeeperRowsRead(Hourly):
    """P9b keeper-rows reader: killing tests for the survivors, and the hostile cases (empty or stage-less rows, a file dated in the future)."""
    def raw(self, text, age=60):
        path = os.path.join(self.dir.name, "keeper.json")
        open(path, "w").write(text)
        os.utime(path, (T0 - age, T0 - age))
        return path

    def run_out(self, extra):
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            hourly.main(self.argv + extra, http=Http(), env=self.env, now=lambda: T0)
        return buf.getvalue()

    def not_checked(self):
        return any(l.get("line", "").startswith("NOT CHECKED: Keeper ledger") for l in self.drift_lines())

    def test_11_the_summary_line_carries_the_shadow_counts(self):
        out = self.run_out(["--keeper-rows", self.keeper_file([{"row": 1712, "stage": 3}])])
        self.assertIn("shadow unexplained 1", out)

    def test_12_the_summary_counts_only_this_hours_shadow_lines(self):
        hour = T0 // 3600
        open(self.drift, "w").write(json.dumps({"key": "x", "kind": "shadow", "hour": hour - 1, "ticket": "9", "explained": False}) + "\n")
        out = self.run_out(["--keeper-rows", self.keeper_file([{"row": 1712, "stage": 3}])])
        self.assertIn("shadow unexplained 1", out)
        self.assertNotIn("shadow unexplained 2", out)

    def test_13_the_summary_counts_only_shadow_kind_lines_of_the_hour(self):
        hour = T0 // 3600
        open(self.drift, "w").write(json.dumps({"key": "y", "kind": "status", "hour": hour, "ticket": "9", "explained": False}) + "\n")
        out = self.run_out(["--keeper-rows", self.keeper_file([{"row": 1712, "stage": 3}])])
        self.assertNotIn("status unexplained", out)
        self.assertIn("shadow unexplained 1", out)

    def test_14_exactly_2_hours_old_is_read_and_2_hours_and_1_second_is_not(self):
        self.assertEqual(hourly.read_keeper_rows(self.keeper_file([{"row": 5, "stage": 3}], age=7200), T0), {"5": "3"})
        self.assertIsNone(hourly.read_keeper_rows(self.keeper_file([{"row": 5, "stage": 3}], age=7201), T0))

    def test_15_rows_that_are_not_a_list_of_dicts_or_a_bare_dict_file_are_not_checked(self):
        for text in ('{"rows": [1, "a", null]}', '[1, 2]', '{"a": 1}', '"text"', '{"rows": "x"}'):
            os.path.exists(self.drift) and os.remove(self.drift)
            self.assertIsNone(hourly.read_keeper_rows(self.raw(text), T0), text)
            self.run_out(["--keeper-rows", self.raw(text)])
            self.assertTrue(self.not_checked(), text)

    def test_16_no_keeper_rows_flag_gives_the_not_checked_line(self):
        self.assertIsNone(hourly.read_keeper_rows(None, T0))
        self.assertIsNone(hourly.read_keeper_rows("", T0))
        self.run_out([])
        self.assertTrue(self.not_checked())

    def test_17_padded_row_and_stage_text_is_stripped(self):
        self.assertEqual(hourly.read_keeper_rows(self.keeper_file([{"row": " 12 ", "stage": 3}]), T0), {"12": "3"})
        self.assertEqual(hourly.read_keeper_rows(self.keeper_file([{"row": "\t12\n", "stage": "in work"}]), T0), {"12": "in work"})

    def test_18_a_row_with_stage_none_or_no_row_is_left_out_not_the_string_None(self):
        got = hourly.read_keeper_rows(self.keeper_file([{"row": 1, "stage": None}, {"row": None, "stage": 3}, {"row": 2, "stage": 3}]), T0)
        self.assertEqual(got, {"2": "3"})

    def test_19_hostile_an_empty_rows_file_or_rows_without_any_stage_is_not_checked(self):
        for rows in ([], [{"row": 1}], [{"row": 1, "stage": None}], [5, "x"]):
            self.assertIsNone(hourly.read_keeper_rows(self.keeper_file(rows), T0), rows)
        os.path.exists(self.drift) and os.remove(self.drift)
        self.run_out(["--keeper-rows", self.keeper_file([])])
        self.assertTrue(self.not_checked())
        self.assertFalse(any(l.get("kind") == "shadow" for l in self.drift_lines()))

    def test_20_hostile_a_file_dated_in_the_future_is_unread(self):
        self.assertIsNone(hourly.read_keeper_rows(self.keeper_file([{"row": 5, "stage": 3}], age=-6 * 3600), T0))
        self.run_out(["--keeper-rows", self.keeper_file([{"row": 5, "stage": 3}], age=-6 * 3600)])
        self.assertTrue(self.not_checked())

    def test_21_a_finished_run_writes_its_run_line_and_a_run_that_stops_on_an_error_writes_none(self):
        self.assertEqual(self.run_it(Http()), 0)
        runs = [json.loads(l) for l in open(self.shadow) if '"RUN"' in l]
        self.assertEqual(runs, [{"kind": "RUN", "now": T0, "exit": 0}])      # the line the 24-consecutive-run rule counts
        os.remove(self.shadow)
        real = hourly.drift_job.run_hour
        hourly.drift_job.run_hour = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            with self.assertRaises(RuntimeError):
                self.run_it(Http())
        finally:
            hourly.drift_job.run_hour = real
        self.assertFalse(any('"RUN"' in l for l in open(self.shadow)))

    def test_22_an_old_int_stage_goes_through_the_new_stage_table(self):
        rows = [{"row": 100 + s, "stage": s} for s in range(9)]
        got = hourly.read_keeper_rows(self.keeper_file(rows), T0)
        self.assertEqual({k: got[str(100 + k)] for k in range(9)}, {0: "0", 1: "1", 2: "2", 3: "3", 4: "4", 5: "4", 6: "4", 7: "5", 8: "6"})

    def test_23_a_mixed_list_reads_the_dict_row_and_does_not_crash(self):
        self.assertEqual(hourly.read_keeper_rows(self.keeper_file([{"row": 7, "stage": 3}, 5]), T0), {"7": "3"})

    def test_24_the_summary_line_carries_the_non_shadow_kinds_too(self):
        real = hourly.drift_job.run_hour
        hourly.drift_job.run_hour = lambda *a, **k: dict(real(*a, **k), kinds=[("status", False, 2)])      # the hour's own drift job found 2 status diffs
        try:
            out = self.run_out(["--keeper-rows", self.keeper_file([{"row": 1712, "stage": 3}])])
        finally:
            hourly.drift_job.run_hour = real
        self.assertIn("drift kinds: shadow unexplained 1; status unexplained 2", out)

    def test_25_a_blank_line_in_the_drift_log_does_not_crash_the_run(self):
        open(self.drift, "w").write("\n   \n")
        self.assertEqual(self.run_it(Http()), 0)

    def test_26_the_same_ticket_with_a_new_stage_pair_in_one_hour_logs_a_new_line_and_a_retry_logs_none(self):
        from bifrost import drift_job
        shadow_lines = lambda: [l for l in self.drift_lines() if l.get("kind") == "shadow"]
        drift_job.compare_hour({"9": "1"}, {"9": "3"}, self.drift, T0)
        drift_job.compare_hour({"9": "1"}, {"9": "3"}, self.drift, T0)      # a retry of the same pair
        self.assertEqual(len(shadow_lines()), 1)
        drift_job.compare_hour({"9": "1"}, {"9": "4"}, self.drift, T0)      # same ticket, same hour, new pair
        self.assertEqual(len(shadow_lines()), 2)

    def test_27_a_file_with_age_exactly_0_is_read(self):
        self.assertEqual(hourly.read_keeper_rows(self.keeper_file([{"row": 5, "stage": 3}], age=0), T0), {"5": "3"})

    def test_28_the_summary_line_with_nothing_says_none(self):
        from bifrost import drift_job
        self.assertEqual(drift_job.summary_line([]), "drift kinds: none")


if __name__ == "__main__":
    unittest.main()
