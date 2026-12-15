"""Row 1969 (V1 gap C-ready-move): tools/ready_fix_tick.py makes the move to Ready with ONE Dum-E board op (project.field.set), at a 5-minute caller. Every handle is a fake: no network, no live KV, no GitHub."""
import json
import os
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import shadow_daily  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, NONE_STAMP, Rig, TDume, clean_env  # noqa: E402
from test_ready_fix_live import GOOD  # noqa: E402

READY = "1 Ready for Build"
FIELD = 4242
ROOT = HERE.parent.parent


class MoveDume(TDume):
    """TDume that also answers project.field.set; board_mode: done | noop | failed | error | raise. The same Dum-E key twice = noop (a repeat is one request)."""

    board_mode = "done"

    def __call__(self, op, repo, target, payload, requester, key, reason="", wait=90):
        if op != "project.field.set":
            return super().__call__(op, repo, target, payload, requester, key, reason, wait)
        self.calls.append((op, payload))
        self.events.append(("dume", op))
        self.keys = getattr(self, "keys", [])
        if self.board_mode == "raise":
            raise OSError("down")
        if self.board_mode != "done":
            return {"status": self.board_mode}
        again = key in self.keys
        self.keys.append(key)
        return {"status": "noop" if again else "done"}

    def moves(self):
        return [p for op, p in self.calls if op == "project.field.set"]


def rig(verdict=CURRENT, board_mode="done", body=GOOD, stage=0):
    r = Rig(body, stage=stage, ready_hash=None, verdict=verdict)
    d = MoveDume(r.events, body, store=lambda k, doc: r.hist.b.d.__setitem__(k, (doc, r.hist.b.d.get(k, (None, 0))[1] + 1)))
    d.board_mode = board_mode
    r.dume = d
    items = [{"id": "PVTI_abc123", "type": "Issue", "content": {"repository": shadow_daily.PLAN_REPO, "number": 7}, "status": "0 Backlog"}]
    r.board_args = ["--board-json", os.path.join(r.tmp, "items.json"), "--options", os.path.join(r.tmp, "opts.json"), "--status-field", str(FIELD)]
    Path(r.tmp, "items.json").write_text(json.dumps(items))
    Path(r.tmp, "opts.json").write_text(json.dumps({"status": {READY: "OPT_READY"}}))
    return r


def apply(r):
    with clean_env():
        return r.run(["--kv", "--apply", "--state", r.state_file()] + r.board_args)


class Move(unittest.TestCase):
    def test_a_stamped_passing_ticket_is_moved_once(self):
        r = rig()
        rc, out = apply(r)
        self.assertEqual(len(r.dume.moves()), 1, out)
        self.assertEqual(r.dume.moves()[0], {"project": 3, "item_id": "PVTI_abc123", "field_id": FIELD, "value": "OPT_READY"})
        self.assertIn("move 7: move to Ready", out)
        self.assertIn("moves=1", out[-1])
        self.assertEqual(rc, 0, out)
        rc2, out2 = apply(r)      # the next sweep: the same Dum-E key, answered noop, still no second move counted as new
        self.assertEqual(len(set(r.dume.keys)), 1, r.dume.keys)
        self.assertEqual(rc2, 0, out2)

    def test_a_failing_or_unstamped_ticket_is_not_moved(self):
        for verdict in (NONE_STAMP, {"pass": True, "codes": [], "stamp": "stale"}, {"pass": False, "codes": [], "stamp": "current"}):
            r = rig(verdict=verdict)
            rc, out = apply(r)
            self.assertEqual(r.dume.moves(), [], (verdict, out))
            self.assertFalse(any(x.startswith("move 7") for x in out), out)
            self.assertIn("moves=0", out[-1])
        r = rig(body=GOOD.replace("## Five items", "**Five items**"))
        rc, out = apply(r)
        self.assertEqual(r.dume.moves(), [], out)

    def test_dry_lists_apply_moves(self):
        r = rig()
        with clean_env():
            rc, out = r.run(["--kv"] + r.board_args)
        self.assertEqual(r.dume.calls, [], out)
        self.assertEqual(r.kv_writes(), [])
        self.assertTrue(any(x.startswith("WOULD move 7") for x in out), out)
        r = rig()
        with clean_env(), self.assertRaises(SystemExit) as cm:
            self._no_requester(r)
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(r.dume.calls, [])
        rc, out = apply(r)
        self.assertEqual(len(r.dume.moves()), 1, out)

    @staticmethod
    def _no_requester(r):
        import ready_fix_tick as tick
        tick.main(["--kv", "--apply", "--state", r.state_file()] + r.board_args, out=lambda x: None, opener=lambda: (r.items, r.hist), dume_loader=lambda: r.dume, board_of=r.board_of)

    def test_a_bad_reply_is_not_counted_as_a_move(self):
        for mode in ("failed", "error", "held", "raise"):
            r = rig(board_mode=mode)
            rc, out = apply(r)
            self.assertEqual(len(r.dume.moves()), 1, (mode, out))      # the op WAS tried
            self.assertIn("moves=0", out[-1], (mode, out))
            self.assertFalse(any(x.startswith("move 7") for x in out), (mode, out))
            self.assertTrue(any("not_checked: 7" in x for x in out), (mode, out))
            self.assertEqual(rc, 2, (mode, out))      # row 2349 AP4: the KV row is written first, so a failed board op after it is exit 2 (it was 1)

    def test_apply_without_the_status_field_or_the_options_is_refused_and_sends_nothing(self):
        """Romanoff 02-12 21:16: --status-field and the options file as tools/board_tick.py; a ticket that needs the move with either missing is REFUSED (line starts REFUSED, listed NOT CHECKED, exit 1, nothing sent). The sweep itself still runs: a global --apply refusal would turn 11 pinned lines of test_g11_ready_fix_tick red (they call --apply with no status field)."""
        r = rig()
        with clean_env():
            rc, out = r.run(["--kv", "--apply", "--requester", "cap", "--state", r.state_file()])
        self.assertEqual(r.dume.moves(), [], out)
        self.assertTrue(any("REFUSED: the move to Ready needs --status-field" in x for x in out), out)
        self.assertTrue(any("not_checked: 7" in x for x in out), out)      # listed, never counted as a move
        self.assertIn("moves=0", out[-1])
        self.assertEqual(rc, 1)


class Doc(unittest.TestCase):
    def test_the_cron_line_is_every_5_minutes(self):
        lines = [ln.strip() for ln in (ROOT / "docs" / "ready-tick-install.md").read_text().splitlines()]
        cron = [ln for ln in lines if re.match(r"^[0-9*/,]+ \* \* \* \* flock ", ln)]
        self.assertEqual(len(cron), 1, cron)
        self.assertTrue(cron[0].startswith("*/5 * * * * flock"), cron)
        self.assertFalse(any(ln.startswith("11 * * * *") for ln in lines))


class Honesty(unittest.TestCase):
    def test_the_pinned_notwired_tests_are_converted_not_deleted(self):
        text = (HERE / "test_g11_ready_fix_tick.py").read_text()
        names = set(re.findall(r"^    def (test_\w+)", text, re.M))
        self.assertEqual(len(names), 15, sorted(names))
        for n in ("test_dry_run_writes_nothing_and_sends_nothing", "test_apply_needs_state_and_calls_drive_live", "test_exit_codes",
                  "test_apply_without_a_requester_is_refused_and_nothing_is_sent"):
            self.assertIn(n, names)
        self.assertNotRegex(text, r"@unittest\.skip|skipTest|unittest\.skip")


if __name__ == "__main__":
    unittest.main()
