"""P5 (row 1826, plan C10): the release driver. Takes the result of a cut and decides, in shadow, the ledger events for each Merged ticket,
the publish request, the macOS filing and the alert to Jarvis. Nothing is written until Jarvis switches it live."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import release_driver  # noqa: E402

TAG = "v2.0.1"
SHA = "c" * 40


def tk(stage=5):
    return {"stage": stage, "merge_sha": SHA}


def cut(ubuntu="pass", macos="pass", published=False, tag=TAG):
    return {"tag": tag, "ubuntu": ubuntu, "macos": macos, "published": published}


def chk(released=(), not_in_tag=()):
    return {"released": list(released), "not_in_tag": [{"ticket": t, "merge_sha": SHA} for t in not_in_tag], "not_checked": [], "notes": [],
            "events": [{"type": "RELEASE_CHECK_PASSED", "result": "pass", "tag": TAG} for _ in released]}


class Recorder:
    def __init__(self, fail_on=()):
        self.items, self.fail_on = [], fail_on

    def write(self, item):
        if item.get("ticket") in self.fail_on:
            raise OSError("down")
        self.items.append(item)


class Events(unittest.TestCase):
    def test_a_released_ticket_gets_one_pass_event_with_the_tag(self):
        rep = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]))
        self.assertEqual(len(rep["events"]), 1)
        ev = rep["events"][0]
        self.assertEqual(ev["ticket"], "1")
        self.assertEqual((ev["event"]["type"], ev["event"]["tag"]), ("RELEASE_CHECK_PASSED", TAG))

    def test_a_ticket_not_in_the_tag_gets_a_fail_event(self):
        rep = release_driver.drive_release({"1": tk()}, cut(), chk(not_in_tag=["1"]))
        self.assertEqual([e["event"]["type"] for e in rep["events"]], ["RELEASE_CHECK_FAILED"])
        self.assertEqual(rep["listed"], ["1"])

    def test_other_stages_get_nothing(self):
        tickets = {str(s): tk(s) for s in (0, 1, 2, 3, 4, 6)}
        rep = release_driver.drive_release(tickets, cut(), chk(released=list(tickets), not_in_tag=list(tickets)))
        self.assertEqual(rep["events"], [])

    def test_the_same_ticket_and_tag_is_done_once(self):
        first = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]))
        self.assertEqual(first["checked"], [("1", TAG)])
        again = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), done=first["checked"])
        self.assertEqual(again["events"], [])


class Publish(unittest.TestCase):
    def test_publish_is_asked_only_when_the_ubuntu_gate_passed(self):
        rep = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]))
        self.assertEqual(rep["publish"], {"tag": TAG})
        self.assertEqual(rep["alerts"], [])
        for bad in ("fail", None):
            rep = release_driver.drive_release({}, cut(ubuntu=bad), chk())
            self.assertIsNone(rep["publish"])
            self.assertEqual(len(rep["alerts"]), 1)
            self.assertEqual(rep["alerts"][0]["to"], "Jarvis")
        rep = release_driver.drive_release({"1": tk()}, cut(published=True), chk(released=["1"]))
        self.assertIsNone(rep["publish"])

    def test_a_macos_failure_or_not_run_files_and_never_blocks(self):
        for m in ("fail", "not_run", None):
            rep = release_driver.drive_release({"1": tk()}, cut(macos=m), chk(released=["1"]))
            self.assertEqual(rep["publish"], {"tag": TAG})
            self.assertEqual(len(rep["filings"]), 1)
            self.assertEqual(rep["filings"][0]["release"], "none")
            self.assertEqual(rep["filings"][0]["board_release"], "Tech Debt - Priority")
            self.assertEqual(rep["alerts"], [])
        self.assertEqual(release_driver.drive_release({"1": tk()}, cut(macos="pass"), chk(released=["1"]))["filings"], [])


class Alerts(unittest.TestCase):
    def test_a_missed_cut_alerts_jarvis_once_and_is_not_checked(self):
        rep = release_driver.drive_release({"1": tk()}, None, chk(released=["1"]))
        self.assertEqual(len(rep["alerts"]), 1)
        self.assertEqual(rep["alerts"][0]["to"], "Jarvis")
        self.assertEqual((rep["events"], rep["publish"], rep["filings"]), ([], None, []))
        self.assertEqual(len(rep["not_checked"]), 1)


class Shadow(unittest.TestCase):
    def test_shadow_writes_nothing_and_a_failed_write_is_not_checked(self):
        r = Recorder()
        rep = release_driver.drive_release({"1": tk()}, cut(macos="fail"), chk(released=["1"]), write=r.write)
        self.assertEqual((rep["shadow"], rep["writes"], r.items), (True, 0, []))
        self.assertEqual(len(rep["events"]), 1)
        rep = release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), live="yes", write=r.write)
        self.assertEqual((rep["shadow"], r.items), (True, []))
        with self.assertRaises(release_driver.DriverError):
            release_driver.drive_release({"1": tk()}, cut(), chk(released=["1"]), live=True)
        bad = Recorder(fail_on=("1",))
        rep = release_driver.drive_release({"1": tk(), "2": tk()}, cut(), chk(released=["1", "2"]), live=True, write=bad.write)
        self.assertEqual(rep["writes"], 2)  # event 2 and the publish request
        self.assertEqual([e["ticket"] for e in rep["events"]], ["2"])
        self.assertEqual([n["ticket"] for n in rep["not_checked"]], ["1"])
        self.assertEqual(rep["checked"], [("2", TAG)])


if __name__ == "__main__":
    unittest.main()
