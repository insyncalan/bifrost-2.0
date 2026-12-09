"""Row 2267 (tick 23): the pin for sweep_tick step 2. ALLOWED ships empty, a live run with no list is refused, a fail item (BUILD_STOPPED, QA_TIMEOUT) is never written even when named, the kill switch (file and env) forces dry with the step-2 list, no --apply is dry, and the install doc has the Step 2 proof section."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_g11_sweep_tick as g  # noqa: E402  (its Base.go takes an injected opener, env dict and Stub KV)

sweep_tick = g.sweep_tick
ROOT = g.ROOT
NOW, H = g.NOW, g.H
STEP2 = "act:baseline,act:measure,log:BUILD_PROGRESS_MEASURED,log:BUILD_STOPPED,log:QA_TIMEOUT"      # a step-2 list that also names the two fail events
DOC = ROOT / "docs" / "sweep-tick-install.md"


def clock(event, hours_ago):
    ts = NOW - hours_ago * H
    return [{"event": event, "ts": ts, "entered": ts, "written": ts}]


class Step2(g.Base):
    rows = {"1": g.row(2), "2": g.row(2)}
    ev = {"1": clock("BUILD_ENTRY_CHECKED", 0), "2": clock("BUILD_ENTRY_CHECKED", 0)}

    def state(self):
        return os.path.join(self.sd, "state.json")

    def test_allowed_ships_empty_and_apply_without_a_list_is_refused(self):
        self.assertEqual(len(sweep_tick.ALLOWED), 0)
        st = self.state()
        Path(st).write_text("{}")      # a usable --state, else another line and code come first
        rc = self.go(self.rows, "--apply", "--state", st, gather=g.read, verify=g.good, events=self.ev)
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.lines), 1)
        self.assertTrue(self.lines[0].startswith("NOT CHECKED: --apply needs an explicit ALLOWED list"), self.lines)
        self.assertEqual(self.kv.guard.calls, [])
        self.assertEqual(json.loads(Path(st).read_text()), {})

    def test_a_fail_item_named_in_allowed_is_never_written(self):
        st = self.state()
        cases = (("BUILD_STOPPED", g.row(2), "BUILD_ENTRY_CHECKED", 5), ("QA_TIMEOUT", g.row(3), "BUILD_EXIT_CHECKED", 3))
        for event, r, clock_event, hrs in cases:
            self.lines.clear()
            rows = {"7": r}
            rc = self.go(rows, "--apply", "--state", st, "--allowed", STEP2, gather=g.read, verify=lambda n, t, d: False, events={"7": clock(clock_event, hrs)})
            self.assertEqual(rc, 2, (event, self.lines))
            self.assertTrue(any("not an allowed write" in ln for ln in self.lines), (event, self.lines))
            self.assertFalse(any(("fail" in k or event in k) for k in json.loads(Path(st).read_text())), event)
            self.assertFalse(any(event in str(c) for c in self.kv.guard.calls), (event, self.kv.guard.calls))

    def dry_checks(self, rc):
        self.assertEqual(rc, 0, self.lines)
        self.assertIn("shadow=True", self.lines[-1])
        self.assertEqual(self.kv.guard.calls, [])

    def test_sweep_tick_off_file_forces_dry_with_the_step2_list(self):
        st = self.state()
        Path(self.sd, "sweep-tick.off").write_text("")
        rc = self.go(self.rows, "--apply", "--state", st, "--allowed", STEP2, gather=g.read, verify=g.good, events=self.ev)
        self.dry_checks(rc)
        self.assertEqual(self.lines.count("sweep tick: kill switch set, dry"), 1)
        self.assertFalse(os.path.exists(st))

    def test_bifrost_sweep_off_env_forces_dry_with_the_step2_list(self):
        st = self.state()
        rc = self.go(self.rows, "--apply", "--state", st, "--allowed", STEP2, gather=g.read, verify=g.good, events=self.ev, env={"BIFROST_SWEEP_OFF": "1"})
        self.dry_checks(rc)
        self.assertEqual(self.lines.count("sweep tick: kill switch set, dry"), 1)
        self.assertFalse(os.path.exists(st))

    def test_no_apply_is_dry_with_the_step2_list(self):
        st = self.state()
        rc = self.go(self.rows, "--allowed", STEP2, gather=g.read, verify=g.good, events=self.ev)
        self.dry_checks(rc)
        self.assertNotIn("sweep tick: kill switch set, dry", self.lines)
        self.assertFalse(os.path.exists(st))


class Doc(unittest.TestCase):
    def test_install_doc_has_the_step2_proof_section(self):
        doc = DOC.read_text()
        self.assertEqual(doc.count("\n## Step 2 proof"), 1)
        sec = doc.split("\n## Step 2 proof", 1)[1].split("\n## ", 1)[0]
        for word in ("kv-read list 2", "sweep-tick.off", "--allowed", "act:baseline", "log:BUILD_PROGRESS_MEASURED", "open work"):
            self.assertIn(word, sec)
        self.assertEqual(sec.count("touch STATE/sweep-tick.off"), 1)
        self.assertIn("--allowed " + STEP2 + "\n", sec)      # the exact F-10 text is the one the tests run


if __name__ == "__main__":
    unittest.main()
