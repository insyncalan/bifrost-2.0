"""P6 (plan C13, goal G11, row 1825): Keeper off and cutover as one command, runbook steps A to I of docs/keeper-off-runbook.md, a recorded result per step
(status, seen value, time in Dubai, command). DRY by default: with no flag it prints steps A to I and touches nothing.
Every outside action (tower crontab, state/dume-keeper-inside.json, the tower verifier, git log, the cutover, ps, the drift check) goes through the injected `env`; the tests pass a fake.
Order of Alan's word: `--run` does steps A to D (read, one save file under the state folder, the cutover dry run). Nothing past step D (E to H) runs without `--go "<text of Alan's word>"`. Step I is `--rollback --go "<text>"`.
A step that errors is recorded "not_checked" and the run stops there; a re-run starts at the first step whose status is not "ok". Step F runs the cutover --apply once: a refusal ("already has events") is recorded as "already_applied", never retried.
`main --run` runs A to D with the real adapters of tools/keeper_off_env.py (exit 0 all ok, 1 a step refused, 2 not checked). `--go "<text>"` runs A to H, `--rollback --go "<text>"` runs step I, both with the real adapters and both need --ts.
The record is a file under the state folder (one line appended per step result): a re-run after a stop, even in a new process, resumes at the first step not recorded ok; a step F recorded ok, already_applied or started is never run again.
Env functions: now, git_log, crontab, feed_last_line(which), exists, read_file, write_file, cutover(args)->(exit, text), ps_keeper, keeper_state_mtimes->(m1, m2 a minute apart), retire_invariants(ids), run_verifier->{exit, failing},
drift_check->{not_checked}, shadow_daily->{exit}, move_test_ticket->{from, to}, restore_cron_line(text), stop_board_writes, load_record, save_record."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger  # noqa: E402

REFUSAL_KV_DB = kv_ledger.REFUSAL
STEPS = {
    "A": "Blockers W9-4a, W9-4b, W9-4c, W9-4i are on origin/main (git log origin/main --oneline)",
    "B": "Keeper cron lines saved under the state folder with their md5 beside them (never overwritten)",
    "C": "Both feed cron lines present (clark-plan run-feed.sh, clark run-feed-clark.sh), each last log line exit 0",
    "D": "Cutover dry run against rows.json (no --apply): exit 0 and the printed count equals --expect",
    "E": "Keeper off: state/dume-keeper-inside.json enabled false (old file saved), no keeper.py in ps, keeper-state.json mtime stopped",
    "F": "Cutover --apply, once: exit 0, created = rows; a second run is refused and recorded",
    "G": "Tower ledger_verify.py: I18 and I21 retired, then run; a failing invariant is named",
    "H": "First checks: drift check with not_checked empty, one shadow_daily, one test ticket moved one stage",
    "I": "ROLLBACK: stop the new board writer by hand first, then restore saved cron lines; this tool stops no writer; events stay in ledger",
}
STEP_CMDS = dict(STEPS, E2="Board stop: comment out the Keeper-era board writers in the crontab (lines saved first with their md5), before step E")
BLOCKERS = ["W9-4a", "W9-4b", "W9-4c", "W9-4i"]
FEEDS = [("clark-plan", "run-feed.sh"), ("clark", "run-feed-clark.sh")]
RETIRE = ["I18", "I21"]
NO_WRITER = "this tool stopped no writer"


def plan_text():
    return "\n".join(["keeper_off: DRY plan (no flag writes anything). Steps:"] + [f" {s}. {t}" for s, t in STEPS.items()] +
                     ["Nothing past step D runs without --go with the text of Alan's word."])


def _md5(t):
    return hashlib.md5(t.encode()).hexdigest()


def _json(t):
    try:
        v = json.loads(t)
        return v if isinstance(v, dict) else None
    except (TypeError, ValueError):
        return None


def _live(text, needle):
    return [ln for ln in text.splitlines() if needle in ln and not ln.lstrip().startswith("#")]


def _r(status, seen, command, **extra):
    return dict(extra, status=status, seen=seen, command=command)


def _a(env, c):
    log = env.git_log()
    miss = [b for b in BLOCKERS if b.lower() not in log.lower()]
    cmd = "git log origin/main --oneline"
    return _r("refused", "not on origin/main: " + ", ".join(miss), cmd) if miss else _r("ok", "all four on origin/main: " + ", ".join(BLOCKERS), cmd)


def _b(env, c):
    cmd, base = "crontab -l (tower), keeper.py lines", c["state_dir"] + "/" + c.get("cron_base", "keeper-cron-saved")
    lines = [ln for ln in env.crontab().splitlines() if "keeper.py" in ln]
    if not lines:
        return _r("not_checked", "no keeper.py line in the crontab", cmd)
    body = "\n".join(lines)
    path, mdp = base + ".txt", base + ".txt.md5"
    if env.exists(path):  # never overwrite a saved copy
        have = env.read_file(path)
        old = env.read_file(mdp) if env.exists(mdp) else ""
        if _md5(have) not in old:
            return _r("not_checked", f"saved file {path} no longer matches its md5", cmd, path=path)
        return _r("ok", f"already saved: path {path} md5 {_md5(have)}", cmd, path=path, md5=_md5(have))
    env.write_file(path, body)
    env.write_file(mdp, f"{_md5(body)}  {path}\n")
    return _r("ok", f"path {path} md5 {_md5(body)}", cmd, path=path, md5=_md5(body))


def _c(env, c):
    cron, cmd, miss = env.crontab(), "crontab -l (tower), feed lines and last feed log line", []
    for repo, sh in FEEDS:
        if not _live(cron, sh + " ") and not _live(cron, sh + ">"):
            miss.append(f"{sh} ({repo})")
    if miss:
        return _r("not_checked", "feed line missing: " + ", ".join(miss), cmd)
    for repo, sh in FEEDS:
        last = env.feed_last_line(repo)
        if "exit 0" not in (last or ""):
            return _r("not_checked", f"{repo} last log line: {last!r}", cmd)
    return _r("ok", "both feed lines present, both last log lines exit 0", cmd)


def _cut_args(c):
    return [c["rows"], "--ts", str(c["ts"]), "--expect", str(c["expect"]), "--db", c["db"]]


def _kv_args(c):
    return [c["rows"], "--ts", str(c["ts"]), "--expect", str(c["expect"]), "--kv"]


def _d_kv(env, c):
    """Step D on the KV ledger: bifrost.cutover --kv, dry. Exit 0 = ok, 1 = a ticket refused, 2 = not checked; the count is read from its last line."""
    args = _kv_args(c)
    cmd = "python3 -m bifrost.cutover " + " ".join(args)
    code, out = env.cutover_kv(args)
    last = [ln for ln in out.splitlines() if ln.strip()][-1:] or [""]
    m = re.match(r"dry run: (\d+) moved, (\d+) already at 0, (\d+) not checked, (\d+) refused$", last[0])
    if code == 1:
        return _r("refused", f"exit 1, output {out!r}", cmd)
    if code != 0 or not m:
        return _r("not_checked", f"exit {code}, output {out!r}, expect {c['expect']}", cmd)
    n = int(m.group(1)) + int(m.group(2))
    if n != c["expect"] or int(m.group(3)) or int(m.group(4)):
        return _r("not_checked", f"exit 0, output {out!r}, expect {c['expect']}", cmd)
    return _r("ok", f"exit 0, count {n} = expect {c['expect']}", cmd)


def _d(env, c):
    if c.get("kv"):
        return _d_kv(env, c)
    args = _cut_args(c)
    cmd = "python3 -m bifrost.cutover " + " ".join(args)
    code, out = env.cutover(args)
    j = _json(out)
    if code != 0 or j is None or j.get("rows") != c["expect"]:
        return _r("not_checked", f"exit {code}, output {out!r}, expect {c['expect']}", cmd)
    return _r("ok", f"exit 0, count {j['rows']} = expect {c['expect']}", cmd)


def _saved_ok(env, path):
    """True when the saved file and its .md5 exist and the md5 matches the text."""
    return bool(path) and env.exists(path) and env.exists(path + ".md5") and _md5(env.read_file(path)) in env.read_file(path + ".md5")


def _e2(env, c):
    """The board stop, run before E (after A to D). Its result is recorded as its own line E2; not_checked here stops the run before E."""
    r = env.stop_board_writes() or {}
    extra = {k: r[k] for k in ("path", "md5") if k in r}
    return _r(r.get("status", "not_checked"), r.get("seen", "board stop gave no result"), STEP_CMDS["E2"], **extra)


def _e_gate(env, c):
    """E runs only when the board stop is recorded ok or already_applied and every saved file exists with its md5; else the reason (a string), nothing is changed."""
    rec = env.load_record()
    e2 = rec.get("E2", {})
    if e2.get("status") not in ("ok", "already_applied"):
        return f"board stop not recorded ok or already_applied (E2: {e2.get('status', 'not run')}): Keeper not switched off"
    cron = rec.get("B", {}).get("path")
    if not _saved_ok(env, cron):
        return f"saved cron file {cron} missing or does not match its md5: Keeper not switched off"
    if e2["status"] == "ok" and not _saved_ok(env, e2.get("path")):
        return f"saved board file {e2.get('path')} missing or does not match its md5: Keeper not switched off"
    return None


def _e(env, c):
    cmd, inside = "set enabled false in state/dume-keeper-inside.json", c["state_dir"] + "/dume-keeper-inside.json"
    why = _e_gate(env, c)
    if why:
        return _r("not_checked", why, cmd)
    old = env.read_file(inside)
    j = _json(old)
    if j is None:
        return _r("not_checked", "inside file unreadable", cmd)
    if j.get("enabled") is False:  # a retry: never save an already-off file as "the original"
        hist = env.record_history("E") if hasattr(env, "record_history") else [env.load_record().get("E", {})]
        saved = next((h["saved"] for h in hist if h.get("saved") and _saved_ok(env, h["saved"]) and (_json(env.read_file(h["saved"])) or {}).get("enabled") is not False), None)
        if saved is None:
            return _r("not_checked", "inside file already off and no saved original: nothing changed", cmd)
        old = env.read_file(saved)  # reuse the first saved file
    else:
        saved = f"{c['state_dir']}/dume-keeper-inside.saved-{env.now().replace(' ', '_').replace(':', '')}.json"
        if env.exists(saved):
            return _r("not_checked", f"{saved} exists, not overwritten", cmd)
        env.write_file(saved, old)
        env.write_file(saved + ".md5", f"{_md5(old)}  {saved}\n")
        if not _saved_ok(env, saved):
            return _r("not_checked", f"saved copy {saved} does not match its md5: inside file not changed", cmd)
        j["enabled"] = False
        env.write_file(inside, json.dumps(j))
    now = _json(env.read_file(inside))
    ps, (m1, m2) = env.ps_keeper(), env.keeper_state_mtimes()
    seen = f"old file {old!r} saved to {saved} md5 {_md5(old)}; enabled {now and now.get('enabled')}; ps {ps!r}; keeper-state mtimes {m1}, {m2}"
    ok = now is not None and now.get("enabled") is False and "keeper.py" not in ps and m1 == m2
    return _r("ok" if ok else "not_checked", seen, cmd, old_file=old, saved=saved, mtimes=[m1, m2])


def _f(env, c):
    if c.get("kv"):
        return _f_kv(env, c)
    args = _cut_args(c) + ["--apply"]
    cmd = "python3 -m bifrost.cutover " + " ".join(args)
    code, out = env.cutover(args)  # once; never retried
    j = _json(out) or {}
    if code == 0 and j.get("created") == c["expect"]:
        return _r("ok", f"exit 0, created {j['created']} = rows", cmd)
    if "already has events" in out:
        return _r("already_applied", f"refused by the cutover, exit {code}: {out}", cmd)
    return _r("not_checked", f"exit {code}, output {out!r}", cmd)


def _f_kv(env, c):
    args = _kv_args(c) + ["--apply"]
    cmd = "python3 -m bifrost.cutover " + " ".join(args)
    code, out = env.cutover_kv(args)  # once; never retried
    last = [ln for ln in out.splitlines() if ln.strip()][-1:] or [""]
    m = re.match(r"applied: (\d+) moved, (\d+) already at 0, (\d+) not checked, (\d+) refused$", last[0])
    if code == 0 and m and int(m.group(1)) + int(m.group(2)) == c["expect"] and not int(m.group(3)) and not int(m.group(4)):
        return _r("ok", f"exit 0, {last[0]}", cmd)
    if "already has events" in out:
        return _r("already_applied", f"refused by the cutover, exit {code}: {out}", cmd)
    return _r("not_checked", f"exit {code}, output {out!r}", cmd)


def _g(env, c):
    cmd = "ledger_verify.py without " + ",".join(RETIRE)
    env.retire_invariants(list(RETIRE))
    v = env.run_verifier()
    if v.get("exit") != 0 or v.get("failing"):
        return _r("not_checked", f"verifier exit {v.get('exit')}, failing: {', '.join(v.get('failing') or []) or 'unnamed'}", cmd)
    seen = f"retired {','.join(RETIRE)}, verifier ran clean"
    k = env.retire_keeper_state() if hasattr(env, "retire_keeper_state") else None  # informational like shadow_daily: its KV part stays not_checked and must not block H
    if k:
        return _r("ok", f"{seen}; keeper state: {k['status']}: {k['seen']}", cmd, keeper_state=k)
    return _r("ok", seen, cmd)


def _h(env, c):
    cmd = "drift check; shadow_daily; test ticket moved one stage"
    d, s, t = env.drift_check(), env.shadow_daily(), env.move_test_ticket()
    if t.get("not_checked"):
        t = dict(t, **{"from": None, "to": None})
    checks = {"drift": {"not_checked": d.get("not_checked"), "ok": not d.get("not_checked")}, "shadow_daily": {"exit": s.get("exit")},
              "test_ticket": dict({"from": t.get("from"), "to": t.get("to"), "ok": isinstance(t.get("from"), int) and t.get("to") == t["from"] + 1}, **({"not_checked": t["not_checked"]} if t.get("not_checked") else {}))}
    ok = checks["drift"]["ok"] and checks["test_ticket"]["ok"]  # shadow_daily is informational now (runbook)
    return _r("ok" if ok else "not_checked", json.dumps(checks, sort_keys=True), cmd, checks=checks)


FUNCS = {"E2": _e2, "A": _a, "B": _b, "C": _c, "D": _d, "E": _e, "F": _f, "G": _g, "H": _h}


def _context(state_dir, expect, ts, rows="rows.json", db="ledger.sqlite", cron_base="keeper-cron-saved", kv=False):
    return {"kv": kv, "state_dir": state_dir, "expect": expect, "ts": ts, "rows": rows, "db": db, "cron_base": cron_base}


def run_step(env, step, state_dir, expect, ts, go=None, rows="rows.json", db="ledger.sqlite", cron_base="keeper-cron-saved", kv=False):
    """Run one step, record its result (time in Dubai) and return it. An error is recorded not_checked."""
    rec = env.load_record()
    if step in ("E2", "E", "F", "G", "H"):
        if not (go or "").strip():
            res = _r("refused", "needs --go with the text of Alan's word", STEP_CMDS[step])
        elif any(rec.get(s, {}).get("status") != "ok" for s in "ABCD"):
            res = _r("refused", "steps A to D are not all recorded ok", STEP_CMDS[step])
        else:
            res = None
    else:
        res = None
    if step == "F" and res is None:  # AP6/AP10: the apply runs once, also across a restart
        prev = rec.get("F", {}).get("status")
        if prev in ("ok", "already_applied"):
            return rec["F"]
        if prev == "started":
            res = _r("not_checked", "step F was started and no result was recorded: check the ledger by hand, not run again", STEP_CMDS["F"])
        else:
            rec["F"] = _r("started", "cutover --apply is starting", STEPS["F"], time=env.now())
            env.save_record(rec)
    if res is None:
        try:
            res = FUNCS[step](env, _context(state_dir, expect, ts, rows, db, cron_base, kv))
        except Exception as e:  # noqa: BLE001 - any failure is "not checked", never "no change"
            res = _r("not_checked", f"{type(e).__name__}: {e}", STEP_CMDS[step])
    res["time"] = env.now()
    rec[step] = res
    env.save_record(rec)
    return res


def run(env, state_dir, expect, ts, go=None, rows="rows.json", db="ledger.sqlite", cron_base="keeper-cron-saved", kv=False):
    """Steps A to H in order. Skips steps already recorded ok. Stops at the first step that is not ok, and before E without the go text."""
    for step in ("A", "B", "C", "D", "E2", "E", "F", "G", "H"):
        st = env.load_record().get(step, {}).get("status")
        if st == "ok" or (step == "E2" and st == "already_applied"):
            continue
        if st == "already_applied":
            return {"stopped_at": step, "record": env.load_record()}
        if step in ("E2", "E", "F", "G", "H") and not (go or "").strip():
            return {"stopped_at": "E" if step == "E2" else step, "record": env.load_record(), "why": "no --go text: nothing past step D"}
        if run_step(env, step, state_dir, expect, ts, go, rows, db, cron_base, kv)["status"] not in ("ok",) + (("already_applied",) if step == "E2" else ()):
            return {"stopped_at": step, "record": env.load_record()}
    return {"stopped_at": None, "record": env.load_record()}


def rollback(env, state_dir, go=None, cron_base="keeper-cron-saved"):
    """Step I: the saved Keeper cron line back (only if its md5 still matches), the board lines an earlier stop saved back (only if their md5 matches), dume-keeper-inside.json restored from the copy step E saved (only if its md5 matches); cutover events stay in the ledger.
    ok only when ALL of these hold: board lines put back with md5 OR the go record says the board stop was already_applied, the inside file restored, the Keeper cron line back. Anything not restored: not_checked. Never pauses a board line."""
    rec, cmd = env.load_record(), STEPS["I"]
    try:
        if not (go or "").strip():
            res = _r("refused", "needs --go with the text of Alan's word", cmd)
        else:
            path = rec.get("B", {}).get("path") or state_dir + "/" + cron_base + ".txt"
            body = env.read_file(path)
            md = env.read_file(path + ".md5") if env.exists(path + ".md5") else ""
            if _md5(body) not in md:
                res = _r("not_checked", f"saved file {path} does not match its md5: nothing put back", cmd)
            else:
                e2 = rec.get("E2", {})
                bpath = (e2.get("path") if e2.get("status") == "ok" else None) or state_dir + "/" + cron_base.replace("keeper-cron", "board-cron") + ".txt"  # saved by an EARLIER board stop; rollback never stops anything itself
                bbody = env.read_file(bpath) if env.exists(bpath) else None
                if bbody is not None and not _saved_ok(env, bpath):
                    return _finish(env, rec, _r("not_checked", f"saved board file {bpath} does not match its md5: nothing put back", cmd))
                inside, spath = state_dir + "/dume-keeper-inside.json", rec.get("E", {}).get("saved")
                sbody = None
                if spath and env.exists(spath):
                    if not _saved_ok(env, spath):
                        return _finish(env, rec, _r("not_checked", f"saved inside file {spath} does not match its md5: nothing put back", cmd))
                    sbody = env.read_file(spath)
                    if (_json(sbody) or {}).get("enabled") is False:
                        return _finish(env, rec, _r("not_checked", f"saved inside file {spath} is already off: nothing put back", cmd))
                env.restore_cron_line(body + ("\n" + bbody if bbody is not None else ""))  # one restore: the Keeper line and, if an earlier stop saved them, the board lines
                ks = env.restore_keeper_state() if hasattr(env, "restore_keeper_state") else None
                tail = "cutover events stay in the ledger (not removed)"
                if bbody is not None:
                    board, board_ok = "saved board lines put back; this tool stopped no writer", True
                elif e2.get("status") == "already_applied":
                    board, board_ok = "no board line was paused by the go: nothing to put back", True
                else:
                    board, board_ok = "board: no saved board file: nothing touched", False
                if sbody is None:
                    sw, sw_ok = "keeper switch: no saved copy of the inside file in the record: not checked", False
                else:
                    if _json(env.read_file(inside)) != _json(sbody):
                        env.write_file(inside, sbody)
                    sw_ok = _json(env.read_file(inside)) == _json(sbody)
                    sw = f"keeper switch put back from {spath} (md5 {_md5(sbody)})" if sw_ok else f"keeper switch not put back: {inside} differs from {spath} after the write"
                res = _r("ok" if board_ok and sw_ok else "not_checked", f"put back {path} (md5 {_md5(body)}); {board}; {sw}; {tail}", cmd)
                if ks:
                    res["status"], res["seen"] = ("ok" if ks["status"] == "ok" and res["status"] == "ok" else "not_checked"), res["seen"] + "; " + ks["seen"]
    except Exception as e:  # noqa: BLE001
        res = _r("not_checked", f"{type(e).__name__}: {e}", cmd)
    return _finish(env, rec, res)


def _finish(env, rec, res):
    if NO_WRITER not in res.get("seen", ""):
        res["seen"] = (res.get("seen", "") + "; " if res.get("seen") else "") + NO_WRITER  # every step I result says it
    res["time"] = env.now()
    rec["I"] = res
    env.save_record(rec)
    return res


def real_env_factory(n):
    import keeper_off_env
    return keeper_off_env.RealEnv(n.state_dir, n.repo, n.engine_dir, allow_apply=bool((n.go or "").strip()), record_name=f"keeper-off-record-{n.ts}",
                        test_ticket=getattr(n, "test_ticket", None), test_bodies=getattr(n, "bodies", None), test_to=getattr(n, "test_to", None), db=getattr(n, "db", None) or "ledger.sqlite", ts=getattr(n, "ts", None), kv=bool(getattr(n, "kv", False)), keeper_state=getattr(n, "keeper_state", None), board_pattern=getattr(n, "board_cron_pattern", None))


def main(argv=None, env_factory=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--run", action="store_true", help="steps A to D, read only except step B's save")
    a.add_argument("--go", help="the text of Alan's word: runs steps A to H (needs --expect and --ts)")
    a.add_argument("--rollback", action="store_true", help="step I, with --go and --ts")
    a.add_argument("--expect", type=int)
    a.add_argument("--ts", type=int)
    a.add_argument("--state-dir", default="~/wo/state")
    a.add_argument("--rows", default="rows.json")
    a.add_argument("--db", default=None, help="the sqlite ledger for step D (default ledger.sqlite); refused with --kv")
    a.add_argument("--kv", action="store_true", help="step D checks the KV ledger (bifrost.cutover --kv, dry) instead of the sqlite file")
    a.add_argument("--test-ticket", help="step H: id of the hand-made TEST ticket to move one stage (without it step H is not_checked: no test ticket given)")
    a.add_argument("--bodies", help="step H: bodies file for back_move (JSON {ticket: body}), only for a test ticket at stage 0")
    a.add_argument("--test-to", help="step H: target stage of the test ticket (default: its next stage; ok needs from+1)")
    a.add_argument("--board-cron-pattern", help="steps E-after and I: regex of the legacy board-writer crontab lines to comment out (default board_autofix.py|board_cleanup.py|ledger.py publish)")
    a.add_argument("--keeper-state", help="step G: path of the Keeper state file (inside the state folder) to copy aside and rename to <name>.retired-<ts>; --rollback renames it back (without it: no keeper state path given)")
    a.add_argument("--repo", default=".", help="git repo for step A")
    a.add_argument("--engine-dir", default="engine", help="cwd for the cutover dry run (step D)")
    n = a.parse_args(argv)
    if n.kv and n.db:
        print(REFUSAL_KV_DB, file=sys.stderr)
        return 2
    if not (n.run or n.go is not None or n.rollback or n.expect is not None or n.ts is not None):
        print(plan_text())
        return 0
    goes = n.go is not None or n.rollback
    if not goes and not n.run:
        print("keeper_off: NOT CHECKED: the real adapters need --run with --expect N and --ts N; nothing was run.")
        return 2
    if goes and (not (n.go or "").strip() or n.ts is None or (n.expect is None and not n.rollback)):
        print("keeper_off: NOT CHECKED: --go needs the text of Alan's word, --expect N and --ts N; --rollback needs --go and --ts; nothing was run.")
        return 2
    if not goes and (n.expect is None or n.ts is None):
        print("keeper_off: NOT CHECKED: the real adapters need --run with --expect N and --ts N; nothing was run.")
        return 2
    if goes and (not n.kv or n.db):
        print("keeper_off: REFUSED: --go and --rollback need --kv and do not take --db (the sqlite ledger is not used on a live apply); nothing was run.")
        return 2
    base = f"keeper-cron-{n.ts}"
    try:
        env = (env_factory or real_env_factory)(n)
        if n.rollback:
            res = {"stopped_at": None, "record": {"I": rollback(env, n.state_dir, go=n.go, cron_base=base)}}
            r = res["record"]["I"]
            print(f"I: {r['status']} | {r['seen']} | {r['command']} | {r.get('time')}")
            return 0 if r["status"] == "ok" else 1 if r["status"] == "refused" else 2
        done = [s for s in "ABCDEFGH" if env.load_record().get(s, {}).get("status") == "ok"]
        if done and len(done) < 8:
            print(f"keeper_off: resuming after step {done[-1]}: steps recorded ok: {', '.join(done)}")
        res = run(env, n.state_dir, n.expect, n.ts, go=n.go, rows=n.rows, db=n.db or "ledger.sqlite", kv=n.kv, cron_base=base)
    except Exception as e:  # noqa: BLE001
        print(f"keeper_off: NOT CHECKED: {type(e).__name__}: {e}")
        return 2
    for s, r in res["record"].items():
        print(f"{s}: {r['status']} | {r['seen']} | {r['command']} | {r.get('time')}")
    if res["stopped_at"] is None:
        return 0
    if res["stopped_at"] == "E" and not (n.go or "").strip():
        return 0 if all(res["record"].get(s, {}).get("status") == "ok" for s in "ABCD") else 2
    st = res["record"][res["stopped_at"]]["status"]
    return 1 if st == "refused" else 2


if __name__ == "__main__":
    sys.exit(main())
