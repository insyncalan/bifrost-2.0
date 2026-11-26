"""Parity (25-11): bifrost/scheduler.py stop_verdict / counted_logs against xstate/core.mjs stopVerdict / countedLogs, the SAME state dicts to both.
Cases: (1) every call box 1's tests (test_box_1_25_11.py) make, recorded while they run; (2) a boundary grid built here.
Node is started once (pattern of xhelpers.py: a node process, JSON in and out). log_due has NO counterpart in core.mjs (grep logDue/log_due/owed: none), so it cannot be compared.
Taken in 25-11 13:48 (Jarvis M21118). F1, a row that is not at Building: the Python says what the machine says, 'early', and a held or a waiting row is 'exempt' with the machine's words. F2, a clear of a wait with `at` and no `ts`, is a LIMIT
of a hand-made row: the machine stores both at its one place (pinned), the Python falls back to stage_since where the machine counts no log (expectedFailure)."""
import copy
import itertools
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from bifrost import scheduler as S  # noqa: E402
import test_box_1_25_11 as B1  # noqa: E402
from xhelpers import XT  # noqa: E402

XDIR = HERE.parent / "xstate"
H, S0, SH = 3600, B1.S0, B1.SH
lg, st, now_h = B1.lg, B1.st, B1.now_h

JS = r"""
import { stopVerdict, countedLogs } from "./core.mjs";
import fs from "node:fs";
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
const out = cases.map((c) => {
  const cfg = { stage_hours: { "2": c.sh }, return_again_after_h: c.again };
  let v, ts;
  try { v = stopVerdict(c.state, c.now, cfg); } catch (e) { v = ["THROW", String(e)]; }
  try { ts = countedLogs(c.state).map((l) => l.ts); } catch (e) { ts = "THROW " + e; }
  return { verdict: v[0], why: typeof v[1] === "string" ? v[1] : null, counted: ts };
});
process.stdout.write(JSON.stringify(out));
"""


def run_js(cases):
    p = subprocess.run(["node", "--input-type=module", "-e", JS], cwd=XDIR, input=json.dumps(cases), capture_output=True, text=True, timeout=120)
    if p.returncode:
        raise RuntimeError(p.stderr[:500])
    return json.loads(p.stdout)


def py(c):
    try:
        v, why = S.stop_verdict(copy.deepcopy(c["state"]), c["now"], tuple(c["sh"]), c["again"])
    except Exception as e:  # noqa: BLE001
        v, why = "THROW " + type(e).__name__, None
    try:
        ts = [l["ts"] for l in S.counted_logs(copy.deepcopy(c["state"]))]
    except Exception as e:  # noqa: BLE001
        ts = "THROW " + type(e).__name__
    return {"verdict": v, "why": why if isinstance(why, str) and v != "stop" else None, "counted": ts}      # (a stop: the machine gives the logs, the Python their line)


def recorded():
    """Every stop_verdict call of box 1's tests, replayed here with the same arguments."""
    got, real = [], S.stop_verdict

    def spy(state, now, sh, again=24):
        got.append({"state": copy.deepcopy(state), "now": now, "sh": list(sh), "again": again})
        return real(state, now, sh, again)
    S.stop_verdict = spy
    try:
        suite = unittest.defaultTestLoader.loadTestsFromModule(B1)
        unittest.TextTestRunner(stream=open("/dev/null", "w")).run(suite)
    finally:
        S.stop_verdict = real
    return got


def grid():
    out = []
    for nlogs, (g_off, now_off), again_off, stage_return in itertools.product((0, 1, 2, 3), ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)), (None,), (False, True)):
        logs = [lg(2), lg(5), lg(5.5)][:nlogs]
        if nlogs >= 2:
            logs[1] = dict(logs[1], at=5 * H + g_off, ts=S0 + 5 * H + g_off)
        s = st(logs)
        now = now_h(6) + now_off
        if stage_return:
            s["stage_return"] = {"ts": now - 24 * H + (0 if again_off is None else again_off)}
        out.append({"state": s, "now": now, "sh": list(SH), "again": 24})
    for dt in (-1, 0, 1):                                   # again = 24 exactly, a second either side
        out.append({"state": st([lg(2), lg(5)], stage_return={"ts": now_h(6) - 24 * H + dt}), "now": now_h(6), "sh": list(SH), "again": 24})
        out.append({"state": st([lg(2), lg(5)], stage_return={"ts": now_h(6) - 5 * H + dt}), "now": now_h(6), "sh": list(SH), "again": 5})
    return out


CASES = recorded() + grid()
JSR = run_js(CASES)
assert len(JSR) == len(CASES) and len(CASES) > 100, (len(JSR), len(CASES))


class Parity(unittest.TestCase):
    def test_same_verdict_and_same_counted_logs_on_every_recorded_and_grid_state(self):
        bad = []
        for i, (c, j) in enumerate(zip(CASES, JSR)):
            p = py(c)
            if p != j:
                bad.append((i, p, j))
        # the known divergences are pinned below as findings; anything else is new
        known = [b for b in bad if _is_known(CASES[b[0]])]
        new = [b for b in bad if not _is_known(CASES[b[0]])]
        self.assertEqual(new, [], f"{len(new)} new differences (first: {new[:1]}); known: {len(known)}")

    def test_the_grid_boundaries_agree(self):
        for c in grid():
            self.assertEqual(py(c), run_js([c])[0], c)


def _is_known(c):
    s = c["state"]
    return (s.get("wait_cleared") is not None and "ts" not in s["wait_cleared"]) \
        or any(isinstance(v, bool) for v in [s.get("evidence_n")])


def one(state, now=None, again=24, sh=SH):
    c = {"state": state, "now": now_h(6) if now is None else now, "sh": list(sh), "again": again}
    return py(c), run_js([c])[0]


class F1(unittest.TestCase):
    def test_a_row_that_is_not_at_building_or_is_held_or_waits(self):
        cases, early, rests = [], ("early", "only a build in Building is stopped"), ("exempt", "a held or waiting row is never stopped")
        for over, want in (*(({"stage": n}, early) for n in (0, 1, 3, 4, 5, 6, 7)), ({"held": {"by": "x"}}, rests), ({"waiting_on": {"target": "x"}}, rests), ({"held": {"by": "x"}, "stage": 3}, early),
                           ({"waiting_on": {"target": "x"}, "stage": 1}, early), ({"held": {"by": "x"}, "waiting_on": {"target": "x"}}, rests)):
            for logs in ([], [lg(2)], [lg(2), lg(5)]):
                for now in (now_h(0), now_h(6) - 1, now_h(6), now_h(40)):
                    cases.append(({"state": st(logs, **over), "now": now, "sh": list(SH), "again": 24}, want))
        for (c, want), j in zip(cases, run_js([c for c, _ in cases]), strict=True):
            p = py(c)
            self.assertEqual((p, (p["verdict"], p["why"])), (j, want), c)


class F2(unittest.TestCase):
    @unittest.expectedFailure
    def test_LIMIT_wait_cleared_without_ts(self):
        # scheduler.counted_logs falls back to stage_since; core.mjs countedLogs uses wait_cleared.ts (undefined: no log counts). No row of the machine is like it: the test below
        p, j = one(st([lg(2), lg(5)], wait_cleared={"at": H}), now=now_h(7))
        self.assertEqual(p["counted"], j["counted"])

    def test_the_machine_stores_both(self):
        t = XT(2)
        for n, h in enumerate((1, 3)):                                                                  # (a later clear takes the place of the earlier one)
            t.ts = t.s["stage_since"] + h * H - 60
            t.do("Head", {"kind": "SET_WAITING_ON", "target": "#1", "since": t.ts, "set_by": "hill"})
            t.ts = t.s["stage_since"] + (h + 1) * H - 60
            t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
            self.assertEqual(t.s["wait_cleared"], {"ts": t.s["stage_since"] + (h + 1) * H, "at": (h + 1) * H}, n)
        u = XT(4)                                                                                       # only at Building
        u.do("Head", {"kind": "SET_WAITING_ON", "target": "#1", "since": u.ts, "set_by": "hill"})
        u.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        self.assertIsNone(u.s["wait_cleared"])


if __name__ == "__main__":
    unittest.main()
