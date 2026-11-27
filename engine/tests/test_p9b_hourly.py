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
                {"content": {"number": 2000, "title": "Row 1712 fix"}, "status": {"name": "3 Build"}, "release": {"text": "1.4"}}]}}}}}
        if "/pulls?" in url:
            return 200, "p", []
        return 200, "e", []        # events: nothing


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


if __name__ == "__main__":
    unittest.main()
