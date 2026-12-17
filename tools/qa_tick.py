#!/usr/bin/env python3
"""C7: the caller of bifrost.qa_tick.qa_tick, on the one ledger, the NATS KV (KVLedger, Alan 30-11 00:00: never a second ledger copy: no sqlite, json or snapshot copy). It reads the tickets at engine
stage 3 (QA) from the KV (kvl.engine_stages()) and the facts of each from a json file (nothing is read from GitHub or the QA server), runs the five QA steps (start, named, reads, order, apply) in one pass
and prints the tick line and the report as json. Dry by default and always plan only: the steps run with RECORDING callbacks (they only list what they would do; the KV is never written, so the dry mode
needs no copy of anything). --apply (G11 R4, row 1889) makes ONLY the apply step real: through bifrost.qa_record it stores the check lines in the row's qa[head8] and the verdict in qa_events, and moves the row 3 -> 4 (QA_PASSED) or 3 -> 2
(QA_FAILED, also from a server fail) in ONE guarded compare-and-set write; start, named, reads and order stay recording (no qa_run.sh, no GitHub). --apply needs --state FILE (the json {"apply_done": [...]} of the keys already applied, read first, written after;
a missing file is a first run): without it, NOT CHECKED, exit 2, zero puts.

  python3 tools/qa_tick.py --kv --facts facts.json [--gh-facts DIR] [--apply --state state.json]       (opens kv_ledger.cli_open('qa-tick'); a KV that cannot be reached prints its one NOT CHECKED line, exit 2)
--gh-facts DIR (row 1904, bifrost.qa_feed): for each ticket at stage 3 the `need`, the by-eye OKs and the read line are MADE (the declared size and risk of named.body, the git diff of merge-base(origin/main, head)...head in start.repo, the row's read record, the BYEYE
comments of DIR/<ticket>-<head8>.json of tools/gh_facts_collect.py) and replace those of the --facts file, which can only raise a check; a ticket whose need or facts file cannot be made loses its reads, order and apply steps (NOT CHECKED, exit 2); a BYEYE OK that must not
count is REFUSED (exit 1). Dry by default as always. Do NOT run --apply --gh-facts live until bifrost PR 675 (the by-eye look-alike check) is on main (row 1904 Q7). Without --gh-facts nothing changes.
--facts: {"<ticket>": {"start": {...}, "named": {...}, "reads": {...}, "order": {...}, "apply": {...}}}, each the facts dict of that driver (see engine/bifrost/qa_tick.py); a missing one is NOT CHECKED.
Exit: 0 done (or nothing to do), 1 a rule REFUSED a write (stale head, row not at stage 3; the other tickets still go on) and nothing was NOT CHECKED, 2 any NOT CHECKED (bad facts, --apply without --state, no live KV, a failed-read key, a row outside the stage rules, missing facts for a ticket, a failed write)."""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, qa_feed, qa_record, qa_tick  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exit_tick  # noqa: E402      # the one open_regular + _load: a FIFO input file is refused, never opened

STEPS = qa_tick.STEPS
QA_ASSIGNEE = "hawkeye"      # row 2374: the one QA server
KV_LINE = "NOT CHECKED: --apply needs --state FILE (the apply_done keys of the apply step), nothing written"


def _tickets(rows):
    """PURE. ({ticket: {stage: 3}} of every ticket at engine stage 3 (QA) whose qa_assignee is hawkeye (row 2374; another stage 3 row is a NOT CHECKED line), [NOT CHECKED line per row whose stage is outside 0..8 or whose (stage, sub_state) is outside the rules]) over {ticket: KV row dict}.
    Per row via kv_ledger.row_engine_stage: a bad row never hides the others and is never silently dropped."""
    out, nc = {}, []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        try:
            st = kv_ledger.row_engine_stage(rows[t], t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % str(e).replace("NOT CHECKED: ", "", 1))
            continue
        if st is None:
            nc.append("NOT CHECKED: ticket %s: KV stage %r is not in 0..8" % (t, rows[t].get("stage") if isinstance(rows[t], dict) else None))
        elif st == 3:
            if rows[t].get("qa_assignee") != QA_ASSIGNEE:      # row 2374: QA acts only on rows assigned to Hawkeye; any other stage 3 row is left alone, never silently stuck
                nc.append("NOT CHECKED: ticket %s: the stage 3 row has no qa_assignee %s (found %s): left alone, nothing run" % (t, QA_ASSIGNEE, repr(rows[t].get("qa_assignee")) if isinstance(rows[t].get("qa_assignee"), str) else "none"))
                continue
            out[t] = {"stage": 3}
    return out, nc


def _plan(tickets, facts, apply_cb=None, state=None):
    """One qa_tick pass with recording callbacks only: nothing is written anywhere. With apply_cb (--apply) the apply step calls it instead (live apply only; the other four stay recording)."""
    plan = {s: [] for s in STEPS}

    def rec(step):
        return lambda *a: plan[step].append(a[-1] if step == "start" else {"ticket": a[0], "data": a[1]})

    def apply(ticket, order, event):
        plan["apply"].append({"ticket": ticket, "order": order, "event": event, "verdict": None})

    steps = {s: rec(s) for s in STEPS}
    steps["apply"] = apply_cb or apply
    rep = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=True, steps=steps, state=state)
    rep["plan"] = plan
    rep["refused"] = []
    return rep


def git_numstat(repo, base, head):
    """The text of `git diff --numstat -z --no-renames <base>...<head>` in repo (-z: no path is quoted, so web/café.html is read as it is) (a read; base and head are full shas checked by qa_feed). Raises on any failure."""
    r = subprocess.run(["git", "-C", repo, "diff", "--numstat", "-z", "--no-renames", "%s...%s" % (base, head)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("git diff exit %d" % r.returncode)
    return r.stdout


def json_load(path):
    return exit_tick._load(path)


def git_merge_base(repo, head):
    """`git merge-base origin/main <head>` in repo (a read). Raises on any failure or when there is no answer."""
    r = subprocess.run(["git", "-C", repo, "merge-base", "origin/main", head], capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError("git merge-base failed")
    return r.stdout.strip()


def run_kv(kvl, facts, apply=False, state=None, now=None, gh_dir=None, numstat=git_numstat, load=json_load, merge_base=git_merge_base):
    """I/O wrapper: the one read is kvl.rows(), then kv_run (never writes) or, with apply and a state dict, apply_run (writes only through qa_record's guarded write). gh_dir (row 1904): the facts of the QA tick are fed by qa_feed first."""
    rows = kvl.rows()
    f = getattr(kvl, "failed_lines", None)
    failed = list(f()) if callable(f) else []
    refused, notes = [], []
    if gh_dir is not None and isinstance(facts, dict) and all(isinstance(v, dict) for v in facts.values()):
        tickets, _ = _tickets(rows)
        facts, nc_x, refused, notes = qa_feed.feed_all(rows, tickets, facts, gh_dir, numstat, load, merge_base)
        failed += nc_x
    if apply and state is not None:
        return apply_run(kvl, rows, facts, state, int(time.time()) if now is None else now, failed=failed, refused_x=refused, notes=notes)
    return kv_run(rows, facts, apply, failed=failed, refused_x=refused, notes=notes)


def apply_run(kvl, rows, facts, state, now, failed=(), refused_x=(), notes=()):
    """--apply: one live qa_tick pass where only `apply` is real (qa_record.make_apply). state = {"apply_done": [...]}, changed in place. -> (exit code, report, []). Exit 2 for any NOT CHECKED (incl. a write that raised), else 1 when a rule REFUSED a write, else 0."""
    if not isinstance(facts, dict) or not all(isinstance(v, dict) for v in facts.values()):
        raise ValueError("not checked: the facts file must be an object of ticket -> facts (an object)")
    tickets, nc = _tickets(rows)
    nc = list(failed) + nc
    held = {}
    for t in tickets:                                                  # the RAW lines of the facts, before qa_order keeps one a check: a bad-time fail dropped there never reaches qa_patch
        a = (facts.get(t) or {}).get("apply")
        bad = qa_record.unreadable_times(a.get("lines"), a.get("head"), a.get("need")) if isinstance(a, dict) else []
        if bad:
            held[t] = bad
    for t, bad in held.items():
        nc.append("NOT CHECKED: ticket %s: no readable finished_at on a line of %s in the facts: no verdict, nothing moved" % (t, ", ".join(bad)))
    tickets = {t: v for t, v in tickets.items() if t not in held}     # that ticket is not run at all: zero writes; the others go on
    outcomes = []
    def server_run_of(t):
        a = (facts.get(t) or {}).get("apply")
        ls = a.get("lines") if isinstance(a, dict) else None
        h = a.get("head") if isinstance(a, dict) else None
        return qa_record.server_run_id(ls, h) if isinstance(ls, list) else None

    st = {"start_done": [], "apply_done": list(state.get("apply_done", []))}
    try:
        rep = _plan(tickets, facts, qa_record.make_apply(kvl, now, outcomes, server_run_of=server_run_of), st)
    finally:
        state["apply_done"] = list(st["apply_done"])                  # the keys of every write that returned, even when the pass stops
    refused = [o for o in outcomes if o["refused"]]
    rt = {o["ticket"] for o in refused}
    rep["not_checked"] = [n for n in rep["not_checked"] if not (n["step"] == "apply" and n["ticket"] in rt and str(n["why"]).startswith("apply failed: " + qa_record.REF))] + nc
    rep["refused"] = ["%s: %s" % (o["ticket"], "; ".join(o["notes"])) for o in refused] + list(refused_x)
    rep["notes"] = list(notes)
    rep["writes"] = [{"ticket": o["ticket"], "verdict": o["verdict"], "moved_to": o["moved_to"], "stored": o["stored"], "rev": o["rev"], "notes": o["notes"]} for o in outcomes if not o["refused"]]
    rep["shadow"], rep["applied"] = False, True
    rep["line"] = qa_tick.tick_line({**rep, "not_checked": [n for n in rep["not_checked"] if isinstance(n, dict)] + [{"ticket": t, "step": "apply"} for t in sorted(held)], "applied": [w["ticket"] for w in rep["writes"] if w["rev"] is not None]})      # the row-level NOT CHECKED lines are text, not {ticket, step}; they stay in the report
    return (2 if rep["not_checked"] else 1 if rep["refused"] else 0), rep, []


def kv_run(rows, facts, apply=False, failed=(), refused_x=(), notes=()):
    """PURE over rows = {ticket: KV row dict}. -> (exit code, report dict or None, lines). Without apply: the shadow tick plus the would-do plan. With apply: NOT CHECKED per ticket in QA, exit 2.
    failed = the NOT CHECKED lines of keys the read could not get. Any NOT CHECKED (failed read, bad row, missing facts, a step) is exit 2, as qa_submit and pickup_path; the report is still printed."""
    if not isinstance(facts, dict) or not all(isinstance(v, dict) for v in facts.values()):
        raise ValueError("not checked: the facts file must be an object of ticket -> facts (an object)")
    tickets, nc = _tickets(rows)
    nc = list(failed) + nc
    if apply:
        return 2, None, ["%s: %s" % (t, KV_LINE) for t in sorted(tickets)] + nc or ["nothing at stage 3 (QA): nothing to apply"]
    shadow = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=False)
    rep = _plan(tickets, facts)
    rep["shadow"], rep["state"] = True, shadow["state"]
    rep["would"] = qa_tick.tick_line({**rep, "shadow": False})
    rep["line"] = qa_tick.tick_line(shadow)
    rep["applied"] = False
    rep["not_checked"] = rep["not_checked"] + nc
    rep["refused"], rep["notes"] = list(refused_x), list(notes)
    return (2 if rep["not_checked"] else 1 if rep["refused"] else 0), rep, []


def _read_state(path):
    """-> {"apply_done": [str, ...]}; a missing file is a first run; anything else unreadable raises ValueError."""
    if not os.path.exists(path):
        return {"apply_done": []}
    d = exit_tick._load(path)
    if not isinstance(d, dict) or not isinstance(d.get("apply_done", []), list) or not all(isinstance(x, str) for x in d.get("apply_done", [])):
        raise ValueError("the state file must be {\"apply_done\": [text, ...]}")
    return {"apply_done": list(d.get("apply_done", []))}


def _write_state(path, state):
    tmp = path + ".tmp"
    Path(tmp).write_text(json.dumps({"apply_done": state["apply_done"]}, indent=1))
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true", required=True, help="the ledger is the KV (the only ledger)")
    ap.add_argument("--facts", required=True)
    ap.add_argument("--gh-facts", help="the folder of tools/gh_facts_collect.py: make need, by-eye OKs and the read line from the row, the git diff and the PR facts (row 1904); without it the --facts file is used as it is")
    ap.add_argument("--apply", action="store_true", help="write the QA results and the verdict move (needs --state); default is a dry plan with zero puts")
    ap.add_argument("--state", help="json file {\"apply_done\": [...]} of the keys already applied; read before, written after --apply (a missing file is a first run)")
    a = ap.parse_args(argv)
    if a.gh_facts is not None and not a.gh_facts.strip():      # row 1904: an empty folder must not turn into 'no flag' and run without the feed
        print("REFUSED: --gh-facts needs a folder (it was empty), nothing read, nothing written")
        return 1
    rc = kv_ledger.refuse_cli(a.kv, None)
    if rc is not None:
        return rc
    try:
        facts = exit_tick._load(a.facts)
    except (OSError, ValueError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    state = None
    if a.apply and a.state:
        try:
            state = _read_state(a.state)
        except (OSError, ValueError) as e:
            print("not checked: state file: %s" % e, file=sys.stderr)
            return 2
        sdir = os.path.dirname(os.path.abspath(a.state))
        if not (os.path.isdir(sdir) and os.access(sdir, os.W_OK | os.X_OK)):
            print("NOT CHECKED: --state directory %s does not exist or is not writable, nothing written" % sdir)
            return 2
    kvl = kv_ledger.cli_open("qa-tick")
    if kvl is None:
        return 2
    try:
        before = list(state["apply_done"]) if state is not None else None
        lost = []                                                     # set when the state file could not be written: the keys of the writes just made

        def save():
            try:
                _write_state(a.state, state)
            except OSError as e:
                lost.append("NOT CHECKED: state file not written: %s: the keys of the writes just made are %s" % (type(e).__name__, [k for k in state["apply_done"] if k not in before]))

        try:
            code, rep, lines = run_kv(kvl, facts, apply=a.apply, state=state, gh_dir=os.path.expanduser(a.gh_facts) if a.gh_facts else None)
        except BaseException:
            if state is not None and state["apply_done"] != before:
                save()                                                # the pass stopped: keep the keys of the writes that returned, so a rerun neither double-writes nor loses
                if lost:
                    print(lost[0])
            raise
        if state is not None:
            save()
    except (ValueError, kv_ledger.NotChecked, qa_tick.DriverError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    finally:
        kvl.close()
    if rep is None:
        print("\n".join(lines))
    else:
        print(rep["line"])
        print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    if lost:
        print(lost[0])
        return 2
    return code


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("qa_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
