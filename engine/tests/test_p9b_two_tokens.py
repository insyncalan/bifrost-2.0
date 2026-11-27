"""P9b: two tokens. The lead-read token (BIFROST_GH_TOKEN: repo reads) goes on every repo read; the project-board token (BIFROST_PROJECT_TOKEN) goes ONLY on the project #3 query
(GraphQL and its REST failover). With no project token the board is not read (NOT CHECKED) and the repo token is never sent to a project call."""
import unittest

from bifrost import hourly

REPO = "o/clark"
BOARD = {"data": {"user": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}}}}


class Spy:
    def __init__(self, board_status=200):
        self.calls, self.board_status = [], board_status

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url, headers.get("Authorization")))
        if url.endswith("/graphql"):
            return self.board_status, None, (BOARD if self.board_status == 200 else None)
        if "/projectsV2/" in url:
            return 200, None, []
        return 200, None, []


def tr(http, project_token="PROJ"):
    return hourly.Transport(http, "LEAD", [REPO], "o", 3, {}, project_token=project_token)


class TheTwoTokens(unittest.TestCase):
    def test_the_graphql_board_query_carries_the_project_token_and_never_the_lead_token(self):
        http = Spy()
        tr(http)._board_graphql()
        self.assertEqual([c[2] for c in http.calls if c[1].endswith("/graphql")], ["Bearer PROJ"])
        self.assertNotIn("Bearer LEAD", [c[2] for c in http.calls])

    def test_the_rest_failover_of_the_board_carries_the_project_token(self):
        http = Spy()
        tr(http)._board_rest()
        self.assertEqual([c[2] for c in http.calls if "/projectsV2/" in c[1]], ["Bearer PROJ"])

    def test_a_repo_read_carries_the_lead_token_and_never_the_project_token(self):
        http = Spy()
        t = tr(http)
        t._read("/repos/%s/issues?per_page=1" % REPO)
        self.assertEqual([c[2] for c in http.calls], ["Bearer LEAD"])

    def test_the_poller_read_carries_the_lead_token_and_never_the_project_token(self):
        http = Spy()
        tr(http)._get("/repos/%s/issues?per_page=1" % REPO, {})
        self.assertEqual([c[2] for c in http.calls], ["Bearer LEAD"])

    def test_the_open_pull_request_list_carries_the_lead_token_and_never_the_project_token(self):
        http = Spy()
        tr(http)._open_prs(REPO)
        self.assertTrue(http.calls)
        self.assertEqual({c[2] for c in http.calls}, {"Bearer LEAD"})

    def test_with_no_project_token_the_board_is_not_read_and_the_lead_token_is_not_sent_to_it(self):
        http = Spy()
        t = tr(http, project_token=None)
        with self.assertRaises(OSError):
            t._board_graphql()
        with self.assertRaises(OSError):
            t._board_rest()
        self.assertEqual(http.calls, [])


if __name__ == "__main__":
    unittest.main()
