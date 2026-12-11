"""Row 2315 AP6 / DoD-6 (reading (a), Jarvis WO-M63731, Romanoff confirms): the publish request the release driver hands off, written by the REAL send-file writer
(release_tick.append_send) and read back by the REAL release_exec (parse_send, plan, then tools/release_exec.py main), arrives as ONE publish request for the tag:
steps 1..5 are planned and step 6 `publish` is HELD, never done; no publish op exists (REFUSED by design, row N10b). Nothing here publishes, signs or uses a token."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import release_driver, release_exec as rx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import release_tick  # noqa: E402
import release_exec as tool  # noqa: E402

TAG = "v2.0.1"
SHA = "c" * 40
CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False}
CHK = {"released": ["1"], "not_in_tag": [], "not_checked": [], "notes": [], "events": []}


def hand_off(send, cut=CUT, checked=CHK):
    """drive_release live=True; the writer appends each publish/filing/alert item to the send file exactly as release_tick.kv_writer does (append_send)."""
    def write(item):
        if item["kind"] in ("publish", "filing", "alert"):
            release_tick.append_send(send, item)
    return release_driver.drive_release({"1": {"stage": 5, "merge_sha": SHA}}, cut, checked, live=True, write=write)


class HandOffReachesReleaseExec(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.send = os.path.join(self.d, "release-send.jsonl")

    def test_the_driver_line_is_one_publish_request_release_exec_reads(self):
        hand_off(self.send)
        parsed = rx.parse_send(Path(self.send).read_text())
        self.assertEqual(parsed["bad"], [])
        self.assertEqual([i for i in parsed["items"] if i["kind"] == "publish"], [{"kind": "publish", "tag": TAG}])

    def test_the_plan_runs_steps_1_to_5_and_holds_step_6_it_never_publishes(self):
        hand_off(self.send)
        items = rx.parse_send(Path(self.send).read_text())["items"]
        recs = rx.plan(items, CUT, release=lambda t: ("ok", "no release yet", "absent"))
        self.assertEqual([(r["step"], r["name"], r["result"]) for r in recs],
                         [(1, "request", "ok"), (2, "cut", "ok"), (3, "release", "ok"), (4, "assets", "skipped"), (5, "macos", "ok"), (6, "publish", "held")])
        self.assertIsNone(rx.OPS["publish"], "no publish op exists")
        self.assertNotIn("publish", rx.ALLOWED_OPS)

    def test_a_red_gate_puts_no_publish_line_in_the_send_file(self):
        for cut in (dict(CUT, ubuntu="fail"), dict(CUT, published=True)):
            hand_off(self.send, cut=cut)
            text = Path(self.send).read_text() if os.path.exists(self.send) else ""
            self.assertEqual([i for i in rx.parse_send(text)["items"] if i["kind"] == "publish"], [], cut)

    def test_a_tag_already_decided_is_not_handed_off_again(self):
        def write(item):
            release_tick.append_send(self.send, item)
        release_driver.drive_release({"1": {"stage": 5, "merge_sha": SHA}}, CUT, CHK, live=True, write=write, decided={("publish", TAG)})
        text = Path(self.send).read_text() if os.path.exists(self.send) else ""
        self.assertEqual([i for i in rx.parse_send(text)["items"] if i["kind"] == "publish"], [])

    def test_the_real_tool_reads_the_send_file_and_prints_step_6_held(self):
        hand_off(self.send)
        Path(self.d, "cut.json").write_text(json.dumps(CUT))
        out = []
        reader = lambda op, a, p: {"releases": [], "count": 0, "complete": True}
        rc = tool.main(["--state-dir", self.d], reader=reader, out=out.append)
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("step 6 publish held" in ln and TAG in ln for ln in out), out)
        self.assertFalse(any("step 6 publish ok" in ln for ln in out), out)


if __name__ == "__main__":
    unittest.main()
