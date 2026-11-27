"""P7-01 gap: the TOWER consumer (tower/dume_consumer.py) executes the issue.label.add request the engine orders for the Mergify queue rule (label `queue`, PR number as target).
Real consumer, fake transport only: no GitHub, no network. The request is built by the engine's own gh_dume.DumeGh.label_add_request, so the two sides are pinned to one shape.
Pins: POST repos/<code repo>/issues/<PR>/labels {"labels": ["queue"]} (the label call goes to the issues endpoint with the PR number, which is what Mergify's
pull_request_rule reads); label already there = noop and no write; undo = issue.label.remove; dry run = no call; missing labels = failed.
Run: cd engine && python3 -m unittest tests.test_p7_01_dume_label_consumer"""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))
import dume_consumer as C  # noqa: E402
import dume_queue as Q  # noqa: E402
from bifrost import gh_dume  # noqa: E402

SLUG = next(iter(gh_dume.REPOS))
CODE = Q.REPOS["code"]
H = "a" * 40


class Gh:
    def __init__(self, labels): self.labels, self.calls = labels, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET": return 200, {"number": 7, "labels": [{"name": n} for n in self.labels]}
        return 200, [{"name": "queue"}]


def req(key="queue:9:" + H):
    r = gh_dume.DumeGh(lambda op, args: None).label_add_request(SLUG, 7, key=key)
    # the engine's request names the repo by alias ("code"); the tower resolves it in dume_queue.request (the same call dume_cli makes)
    return Q.request(r["op"], r["repo"], r["target"], r["payload"], "engine", key=r["key"])


class P701(unittest.TestCase):
    def test_1_engine_request_adds_the_queue_label_on_the_pr_issue_endpoint(self):
        g = Gh([])
        res = C.execute(req(), False, g)
        self.assertEqual(res["status"], "done")
        self.assertEqual(res["detail"]["changed"], ["queue"])
        self.assertEqual(g.calls[-1], ("POST", "repos/%s/issues/7/labels" % CODE, {"labels": ["queue"]}))
        self.assertEqual(len([c for c in g.calls if c[0] != "GET"]), 1)

    def test_2_label_already_there_is_a_noop_with_no_write(self):
        g = Gh(["queue", "bug"])
        res = C.execute(req(), False, g)
        self.assertEqual(res["status"], "noop")
        self.assertEqual([c for c in g.calls if c[0] != "GET"], [])

    def test_3_the_undo_is_label_remove_of_the_same_label(self):
        res = C.execute(req(), False, Gh(["bug"]))
        self.assertEqual(res["detail"]["_undo"], dict(op="issue.label.remove", payload=dict(labels=["queue"])))

    def test_4_dry_run_makes_no_github_call(self):
        g = Gh([])
        res = C.execute(req(), True, g)
        self.assertEqual((res["status"], g.calls), ("dry_run", []))
        self.assertEqual(res["detail"]["would"], ['POST repos/%s/issues/7/labels {"labels": ["queue"]}' % CODE])

    def test_5_a_request_without_labels_fails_and_writes_nothing(self):
        g = Gh([])
        res = C.execute(dict(req(), payload={}), False, g)
        self.assertEqual(res["status"], "failed")
        self.assertEqual(g.calls, [])


if __name__ == "__main__":
    unittest.main()
