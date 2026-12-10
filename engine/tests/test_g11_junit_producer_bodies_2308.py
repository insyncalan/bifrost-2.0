"""Row 2308 (AP1-AP4): tools/junit_producer_cron.py reads the ticket body from the Dum-E store when --bodies is absent, unwraps a v2 bodies file, keeps a plain map.
No network, no store, no gh: the store reader and the dume/gate calls are fakes (helpers of test_g11_qa_junit_producer)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, H1, Fake, row, writes_junit, q  # noqa: E402

NAMED = ["tests/test_x.py::test_one", "tests/test_x.py::test_two"]      # exit_facts._named strips the engine/ prefix


class Store:
    """fake of pickup_inputs.Live: doc(t) -> the stored issue document or None"""
    def __init__(self, docs=None, boom=False):
        self.docs, self.boom, self.asked = docs or {}, boom, []

    def doc(self, t):
        self.asked.append(str(t))
        if self.boom:
            raise OSError("store down")
        return self.docs.get(str(t))


class Bodies(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        os.makedirs(os.path.join(self.mirror, q.MIRROR_REPO))
        self.out = []

    def main(self, extra, store, fake):
        argv = ["--apply", "--runs", self.runs, "--mirror", self.mirror] + extra
        return q.main(argv, reader=lambda: ({"1": row(5, H1)}, None), out=self.out.append, run=fake, store=store)

    def named(self):
        p = Path(self.runs) / "named" / "5.txt"
        return p.read_text().split() if p.exists() else None

    def bodies_file(self, data):
        p = os.path.join(self.tmp, "bodies.json")
        Path(p).write_text(data if isinstance(data, str) else json.dumps(data))
        return p

    def ran_nothing(self, fake):
        self.assertEqual(fake.calls, [])
        self.assertIsNone(self.named())
        self.assertEqual([x for x in self.out if x.startswith("NOT CHECKED: ticket 1:")].__len__(), 1, self.out)

    def test_no_bodies_file_reads_the_store(self):
        store = Store({"1": {"body": BODY, "comments": []}})
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.main([], store, fake), 0, self.out)
        self.assertEqual(store.asked, ["1"])
        self.assertEqual(self.named(), NAMED)
        self.assertTrue((Path(self.runs) / "facts" / ("5-" + H1[:8]) / "junit.xml").is_file())
        # the cron line no longer needs --bodies
        out = []
        self.assertEqual(q.main(["--print-cron", "--state-dir", "/s"], out=out.append), 0)
        cron = [x for x in out if not x.startswith("#")]
        self.assertEqual(len(cron), 1)
        self.assertNotIn("--bodies", cron[0])
        self.assertNotIn("--apply", cron[0])

    def test_a_v2_bodies_file_is_unwrapped(self):
        p = self.bodies_file({"version": 2, "written": 1, "bodies": {"1": BODY}})
        store = Store()
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.main(["--bodies", p], store, fake), 0, self.out)
        self.assertEqual(self.named(), NAMED)
        self.assertEqual(store.asked, [])

    def test_a_plain_bodies_file_still_works(self):
        p = self.bodies_file({"1": BODY})
        store = Store()
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.main(["--bodies", p], store, fake), 0, self.out)
        self.assertEqual(self.named(), NAMED)
        self.assertEqual(store.asked, [])

    def test_an_unreadable_body_is_not_checked(self):
        cases = {
            "no store copy": ([], Store()),
            "store raises": ([], Store(boom=True)),
            "doc is not a dict": ([], Store({"1": ["x"]})),
            "body not text": ([], Store({"1": {"body": 7}})),
            "body blank": ([], Store({"1": {"body": "  \n"}})),
            "plain map lacks the ticket": (["--bodies", self.bodies_file({"2": BODY})], Store()),
            "v2 file without bodies": (["--bodies", self.bodies_file({"version": 2, "written": 1})], Store()),
            "v2 bodies not an object": (["--bodies", self.bodies_file({"version": 2, "bodies": [BODY]})], Store()),
            "map body blank": (["--bodies", self.bodies_file({"1": ""})], Store()),
            "map body not text": (["--bodies", self.bodies_file({"1": 5})], Store()),
        }
        for name, (extra, store) in cases.items():
            with self.subTest(name):
                self.out.clear()
                fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
                self.assertEqual(self.main(extra, store, fake), 2, self.out)
                self.ran_nothing(fake)
        # a file that cannot be read stops the tick as before, nothing runs
        for name, data in (("bad json", "{"), ("a list", "[]")):
            with self.subTest(name):
                self.out.clear()
                fake = Fake(self.runs)
                self.assertEqual(self.main(["--bodies", self.bodies_file(data)], Store(), fake), 2, self.out)
                self.assertEqual(fake.calls, [])
                self.assertTrue(self.out[0].startswith("NOT CHECKED"), self.out)

    def test_without_apply_nothing_is_read_or_run(self):
        store = Store({"1": {"body": BODY}})
        fake = Fake(self.runs)
        rc = q.main(["--runs", self.runs, "--mirror", self.mirror], reader=lambda: ({"1": row(5, H1)}, None), out=self.out.append, run=fake, store=store)
        self.assertEqual((rc, fake.calls), (0, []))
        self.assertTrue(any(x.startswith("dry: would fetch") for x in self.out), self.out)
        self.assertIsNone(self.named())


if __name__ == "__main__":
    unittest.main()
