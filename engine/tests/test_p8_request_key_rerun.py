"""P8 D8 (rehearsal-3 on the tower, 21:41): a cut re-run on the SAME rehearsal tag name passed the tag step with no tag on GitHub (the draft then failed
"tag does not exist"). The real request wrapper (release/dume_steps.dume_request) keys each the gateway request by op + payload, so a second run sent the same key for
commit.get {ref: tag} and got the first run's answer back (cause NOT verified on the tower: the key is read here, the cache behaviour is the gateway's).
Rules tested: a READ (get/list/search/checks/log/diff/timeline/fetch/download) and any request that names a rehearsal- tag carry a per-run id in the key, so another run
asks again; inside one run the key is the same (a retry is still one request); a WRITE for a real tag keeps its old key (a retry after a partial run must not make a second draft).

LIMIT: a fake dume_client that caches by key like the tower's result-per-key rule is described in its docstring; no real the gateway, no GitHub.
Run: cd engine && python3 -m unittest tests.test_p8_request_key_rerun"""
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
import dume_steps  # noqa: E402

SHA = "a" * 40


class Tower:
    """A fake dume_client.send that answers like the gateway: ONE result per idempotency key (the first answer is kept and sent again for the same key).
    `tags` is the GitHub it acts on: the tags that exist."""
    def __init__(self):
        self.tags, self.results, self.sent = {}, {}, []

    def send(self, op, repo, target, payload, requester, key, reason="", wait=90):
        self.sent.append((op, key))
        if key in self.results:
            return self.results[key]
        if op == "commit.get":
            sha = self.tags.get(payload["ref"])
            res = {"status": "done", "detail": {"sha": sha}} if sha else {"status": "failed", "error": "HTTP 404 Not Found"}
        elif op == "git.ref.create":
            self.tags[payload["ref"].replace("refs/tags/", "")] = payload["sha"]
            res = {"status": "done"}
        else:
            res = {"status": "done", "detail": {}}
        self.results[key] = res
        return res


class Key(unittest.TestCase):
    def test_a_read_has_another_key_in_another_run_and_the_same_key_in_one_run(self):
        for op, payload in (("commit.get", {"ref": "v1.3.15"}), ("run.list", {"branch": "v1.3.15"}), ("release.list", {}), ("run.artifact.download", {"run_id": 5})):
            with self.subTest(op=op):
                self.assertNotEqual(dume_steps.request_key(op, payload, "", "run-A"), dume_steps.request_key(op, payload, "", "run-B"))
                self.assertEqual(dume_steps.request_key(op, payload, "", "run-A"), dume_steps.request_key(op, payload, "", "run-A"))

    def test_a_write_for_a_real_tag_keeps_its_old_key_so_a_retry_is_still_one_request(self):
        payload = {"tag": "v1.3.15", "title": "clark 1.3.15", "notes_file": "/x/n.md", "prerelease": False}
        old = "cut:release-create_draft:" + hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
        self.assertEqual(dume_steps.request_key("release.create_draft", payload, "", "run-A"), old)
        self.assertEqual(dume_steps.request_key("release.create_draft", payload, "", "run-B"), old)

    def test_a_write_that_names_a_rehearsal_tag_has_another_key_in_another_run(self):
        for op, payload in (("git.ref.create", {"ref": "refs/tags/rehearsal-3", "sha": SHA}), ("release.create_draft", {"tag": "rehearsal-3", "title": "t", "notes_file": "/x", "prerelease": False})):
            with self.subTest(op=op):
                self.assertNotEqual(dume_steps.request_key(op, payload, "", "run-A"), dume_steps.request_key(op, payload, "", "run-B"))

    def test_every_read_word_has_its_own_op_with_another_key_in_another_run(self):
        """One op per word of READ_WORDS: dropping a word from the list must fail here."""
        ops = {"get": "commit.get", "list": "run.list", "search": "pr.search", "checks": "commit.checks", "log": "run.log", "diff": "pr.diff",
               "timeline": "issue.timeline", "fetch": "git.fetch", "download": "run.artifact.download"}
        self.assertEqual(set(ops), set(dume_steps.READ_WORDS))
        for word, op in ops.items():
            with self.subTest(word=word):
                self.assertNotEqual(dume_steps.request_key(op, {"n": 1}, "", "run-A"), dume_steps.request_key(op, {"n": 1}, "", "run-B"))

    def test_two_wrappers_made_with_no_run_id_are_two_runs(self):
        sent = []
        fake = mock.Mock(send=lambda op, repo, target, payload, requester, key, reason="", wait=90: sent.append(key) or {"status": "done"})
        with mock.patch.dict(sys.modules, {"dume_client": fake}):
            dume_steps.dume_request("tester")("commit.get", {"ref": "rehearsal-3"})
            dume_steps.dume_request("tester")("commit.get", {"ref": "rehearsal-3"})
            again = dume_steps.dume_request("tester")
            again("commit.get", {"ref": "rehearsal-3"})
            again("commit.get", {"ref": "rehearsal-3"})
        self.assertNotEqual(sent[0], sent[1])                       # no run_id: each wrapper is its own run
        self.assertEqual(sent[2], sent[3])                          # one wrapper: the same key

    def test_the_target_still_tells_two_requests_apart(self):
        a = dume_steps.request_key("project.item.add", {"project": 3}, 901, "run-A")
        self.assertNotEqual(a, dume_steps.request_key("project.item.add", {"project": 3}, 902, "run-A"))


class TagReuse(unittest.TestCase):
    def test_a_second_run_on_a_rehearsal_tag_deleted_after_the_first_makes_the_tag_again(self):
        tower = Tower()
        for run in ("run-1", "run-2"):
            with mock.patch.dict(sys.modules, {"dume_client": tower}):
                req = dume_steps.dume_request("tester", run_id=run)
                steps = dume_steps.DumeSteps(req, ops=("commit.get", "git.ref.create"))
                steps.tag(SHA, "rehearsal-3")
            self.assertIn("rehearsal-3", tower.tags, run)
            del tower.tags["rehearsal-3"]                               # the cleanup of the rehearsal: the tag is deleted on GitHub
        self.assertEqual([op for op, _ in tower.sent if op == "git.ref.create"], ["git.ref.create"] * 2)

    def test_one_run_asking_twice_is_one_request_to_the_tower(self):
        tower = Tower()
        with mock.patch.dict(sys.modules, {"dume_client": tower}):
            req = dume_steps.dume_request("tester", run_id="run-1")
            req("commit.get", {"ref": "rehearsal-3"})
            req("commit.get", {"ref": "rehearsal-3"})
        self.assertEqual(len({k for _, k in tower.sent}), 1)


if __name__ == "__main__":
    unittest.main()
