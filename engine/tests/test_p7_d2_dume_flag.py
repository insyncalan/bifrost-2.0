"""P7 D2: hourly.main can read the conflict of a queued PR through Dum-E (pr.get) BEHIND a flag that is off by default.
hourly.main passes a Dum-E get into Transport (dume_get) only with --dume-conflicts; without it Transport gets none and reads pulls/N
(test_p7_d2_dume_wire test_8 and test_10 pin that default). Gap 2 (DumeGh.pr and mergeable_state) is NOT in this change: it cannot keep test_1 and test_6 of test_p7_d2_adapter unchanged.
Fakes only: a fake Dum-E transport and a fake http. No subprocess, no network, no live run. NOT built here: the live executor flag, the live run, the Dum-E login.
Run: cd engine && python3 -m unittest tests.test_p7_d2_dume_flag"""
import os
import tempfile
import unittest
from unittest import mock

from bifrost import gh_dume, hourly
from tests import test_p7_d2_conflict
from tests.test_p9b_live_reads import H, pull

T0 = 3600 * 10
REPO = next(iter(gh_dume.REPOS))      # the one repo the Dum-E read serves


class DumeFlag(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="p7d2-flag-")
        self.addCleanup(d.cleanup)
        self.argv = ["--repos", REPO] + [x for n in ("ledger", "drift-log", "shadow", "state") for x in ("--" + n, os.path.join(d.name, n))]
        self.env = {"BIFROST_GH_TOKEN": "tok-fixture"}
        self.paths, self.kw, self.dume_calls = [], [], []

    def http(self, method, url, headers, data=None):
        p = url.split("api.github.com", 1)[1]
        self.paths.append(p)
        if "/pulls?state=open" in p:
            return 200, None, [pull("unknown")]
        if p.endswith("/pulls/2500"):
            return 200, "e", pull("dirty")
        return 200, None, []

    def transport(self, op, args):
        self.dume_calls.append((op, args))
        return {"status": "done", "detail": {"pr": test_p7_d2_conflict.detail(head_sha=H)}}

    def run_main(self, extra=()):
        real = hourly.Transport

        def spy(*a, **kw):
            self.kw.append(kw)
            return real(*a, **kw)
        with mock.patch.object(hourly, "Transport", spy):
            return hourly.main(self.argv + list(extra), http=self.http, env=self.env, now=lambda: T0, make_dume_transport=lambda: self.transport)

    def test_11_flag_off_by_default_transport_gets_no_dume_get_and_reads_pulls_n(self):
        self.assertEqual(self.run_main(), 0)
        self.assertIsNone(self.kw[0].get("dume_get"))
        self.assertTrue([p for p in self.paths if p.endswith("/pulls/2500")], self.paths)
        self.assertEqual(self.dume_calls, [])

    def test_12_flag_on_transport_gets_dume_get_and_the_conflict_read_skips_pulls_n(self):
        self.assertEqual(self.run_main(["--dume-conflicts"]), 0)
        self.assertTrue(callable(self.kw[0].get("dume_get")))
        self.assertFalse([p for p in self.paths if p.endswith("/pulls/2500")], self.paths)
        self.assertEqual([(o, a["repo"], a["target"], a["payload"]) for o, a in self.dume_calls], [("pr.get", "code", "2500", {})])

    def test_13_the_dume_get_gives_the_flat_pr_detail_and_raises_on_a_bad_reply_or_a_foreign_repo(self):
        g = hourly.dume_pr_getter(self.transport)
        self.assertEqual(g(REPO, 2500)["mergeable_state"], "dirty")
        for bad in ({"status": "failed", "detail": {}}, None, {"status": "done", "detail": {}}):
            with self.assertRaises(Exception):
                hourly.dume_pr_getter(lambda op, args, b=bad: b)(REPO, 2500)
        with self.assertRaises(Exception):
            g("other/repo", 1)


if __name__ == "__main__":
    unittest.main()
