#!/usr/bin/env python3
"""qa_facts_make (row 1991, G11, N7b): the producer of the facts file that tools/qa_tick.py --facts reads (until now a hand file). It decides nothing; the checks stay qa_results' and qa_glue's.

    python3 tools/qa_facts_make.py --bodies FILE --repo DIR [--clark-repo DIR] [--runs DIR] [--out FILE] [--write] [--base-file FILE] [--now EPOCH]
                                   [--run --live-file FILE [--max-runs N] [--timeout SECONDS]]

For every ticket at KV engine stage 3 (QA) that has a PR number and a full head, it reads the QA Server run folder RUNS/<pr>-<head8>/ that tools/qa_server/qa_run.sh wrote and makes the entry
{start, named, order, apply} of qa_tick: the lines test_honesty, ci and server (made by qa_glue and qa_results, with run_id and finished_at from the mtime of verdict.txt), start {repo, head, base, verdict_heads, facts_verdict},
named {body, added}, and order and apply {head, need, lines}. `reads` is made by qa_feed (--gh-facts of qa_tick). No `scope` line is made: no scope producer is in this repo (N17), so QA_PASSED stays owed; QA_FAILED can come out. The `server` line follows the first word of verdict.txt: QA_FAILED (any cause) fail, NOT_CHECKED not checked (with test_honesty not checked), PASS pass.
  --bodies FILE   {ticket: ticket body text} (its DoD- lines name the tests). --base-file FILE  optional {ticket: base sha}; without it the base is `git merge-base origin/main <head>` in --repo.
Dry is the default: it prints the facts it would write and `would write <n> tickets`, writes no file, starts no process, puts nothing in the KV (the handle is only read). --write writes the whole file at once (temp file in the same folder,
fsync, os.replace), mode 0600; an --out that is a FIFO, a link or a folder, or whose folder is missing, is REFUSED (exit 2, dry too). A ticket that is NOT CHECKED is left out of the file.
--run starts `bash <repo>/tools/qa_server/qa_run.sh <pr>` for each ticket that has no valid run folder for its head, only with --live-file FILE naming a regular file a person made (the switch stays off until a person creates it; this tool never creates it),
at most --max-runs per pass (default 1), under a non-blocking lock <out>.lock. Two runs of one PR must not overlap. --timeout default 1800 seconds is a guess, NOT CHECKED against a real run.
Every printed line is escaped. Exit 0 = all made, 2 = anything NOT CHECKED, a REFUSED rule or a bad argument (exit 1 is not used).
LIMIT: not run against the real QA Server box, KV, gh login or tower crontab (NOT CHECKED); a run folder of a local run (ref `local`) is not read."""
import argparse
import fcntl
import json
import os
import re
import stat
import time
import subprocess
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import exit_check, kv_ledger, qa_glue, qa_results  # noqa: E402
import exit_tick  # noqa: E402
import qa_tick  # noqa: E402
DEFAULT_RUNS = "/home/creaite/bifrost2/qa-runs/facts"
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
MAX_INPUT = 8 * 1024 * 1024      # the bodies and base files
MAX_RUN_FILE = 1024 * 1024       # verdict.txt, test_honesty.json, ci_runs.json of one run
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
LIVE_WORD = "REFUSED: --run needs --live-file FILE and that file must exist"


class NotChecked(Exception):
    pass


def _line(x):
    return " ".join(str(x).split())[:200]


def _no_nan(x):
    raise ValueError("NaN or Infinity in json")


def _read(path, cap):
    fd = exit_tick.open_regular(path, os.O_RDONLY)
    try:
        data = b""
        while len(data) <= cap:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > cap:
        raise ValueError("file too big (over %d bytes)" % cap)
    return data


def _json(path, cap):
    try:
        return json.loads(_read(path, cap).decode("utf-8"), parse_constant=_no_nan)
    except RecursionError:
        raise ValueError("json nested too deep") from None


def _load_object(path, what):
    try:
        d = _json(path, MAX_INPUT)
    except (OSError, ValueError) as e:
        raise NotChecked("the %s file could not be read (%s)" % (what, type(e).__name__)) from None
    if not isinstance(d, dict):
        raise NotChecked("the %s file is not a json object" % what)
    return d


def _folder(runs, pr, head):
    return os.path.join(runs, "%s-%s" % (pr, head[:8]))


def _server_line(word, names, ticket, head, run_id, finished_at):
    """The `server` line of one run, from the verdict word (the line carries the row number): QA_FAILED (any cause words) -> fail, with the cause words as `evidence`; PASS -> pass; anything else (NOT_CHECKED) -> not checked.
    Never a pass unless the word is PASS. verdict_event turns a server fail into QA_FAILED; a not-checked server line is paired with a not-checked test_honesty line (see lines_of), which is what holds QA_PASSED back."""
    res = "fail" if word == "QA_FAILED" else "pass" if word == "PASS" else "not checked"
    line = {"check": "server", "ticket": ticket, "head": head, "result": res, "run_id": run_id, "finished_at": finished_at}
    if res != "pass":
        line["evidence"] = "verdict %s %s" % (word, _line(" ".join(names)))
    return line


MAX_AGE = 24 * 3600      # verdict.txt older than 24 h before `now`, or dated after `now` (60 s of clock skew allowed), is not a fresh run of this head
SKEW = 60


def lines_of(run_dir, ticket, pr, head, now=None):
    """-> ([test_honesty, ci (if ci_runs.json exists), server lines], True) of the run folder of PR `pr` and head; raises NotChecked when the folder or its verdict.txt is missing, unreadable, or for another ref or head8.
    The verdict is checked with the PR number (the ref of qa_run.sh), the lines carry the row number `ticket`."""
    try:
        if not stat.S_ISDIR(os.lstat(run_dir).st_mode):
            raise NotChecked("the QA run folder is not a folder")
    except OSError:
        raise NotChecked("no QA run folder for head %s (RUNS/%s-%s)" % (head[:8], pr, head[:8])) from None
    try:
        _read(os.path.join(run_dir, "verdict.txt"), MAX_RUN_FILE)       # a FIFO, a link or a huge file is never handed to qa_glue
    except (OSError, ValueError) as e:
        raise NotChecked("verdict.txt could not be read (%s)" % type(e).__name__) from None
    word, names = qa_glue.server_verdict(run_dir, str(pr), head)
    stamp = qa_glue.run_stamp(run_dir)
    if word is None or stamp is None:
        raise NotChecked("verdict.txt is not a QA verdict for PR %s and head %s" % (pr, head[:8]))
    run_id, finished_at = stamp
    raw = _read(os.path.join(run_dir, "verdict.txt"), MAX_RUN_FILE).decode("utf-8", "replace")
    last = (raw[:-1] if raw.endswith("\n") else raw).split("\n")[-1]      # exact: one final newline is the writer's, a blank line or a space after PASS is not
    if word == "PASS" and (last.split(" ")[:4] != ["QA", str(pr), head[:8], "PASS"] or last.endswith(" ")):       # row 2406: `QA <pr> <head8> PASS` with one space each, then the end of the line or a space and the writer's free text (qa_run.sh always adds it, and never ends the line with a space); `PASS.` and `PASSED` are other words
        raise NotChecked("verdict.txt PASS line does not start with 'QA %s %s PASS' (other spacing, or another word after the head)" % (pr, head[:8]))
    if now is not None:
        if isinstance(now, bool) or not isinstance(now, (int, float)) or now != now or now in (float("inf"), float("-inf")):
            raise NotChecked("the clock value is not a finite number: verdict age NOT CHECKED")
    if now is not None and (run_id < int(now) - MAX_AGE or run_id > int(now) + SKEW):      # now=None (the facts writer CLI, its old tests with fixed stamps): no freshness here; qa_submit, the only writer of a verdict, always passes it
        raise NotChecked("verdict.txt is not from a run of the last %d hours (mtime %s, now %s): stale or in the future" % (MAX_AGE // 3600, run_id, int(now)))
    named = "test_honesty" in names
    code = 1 if (word == "QA_FAILED" and named) else 2 if word == "NOT_CHECKED" else 0      # a NOT_CHECKED run never lets test_honesty pass (qa_glue ignores a server "not checked" line, so this is what blocks QA_PASSED)
    try:
        honesty = _read(os.path.join(run_dir, "test_honesty.json"), MAX_RUN_FILE).decode("utf-8")
    except (OSError, ValueError):
        honesty = None                                                    # no usable file: qa_results.result says "not checked"
    lines = [qa_results.result("test_honesty", code, honesty, ticket, head, run_id, finished_at)]
    ci_path = os.path.join(run_dir, "ci_runs.json")
    if os.path.lexists(ci_path):                                          # a local run has none: no ci line
        try:
            runs = _json(ci_path, MAX_RUN_FILE)
        except (OSError, ValueError):
            runs = None
        if isinstance(runs, list):
            runs = [dict(r, head_sha=head) if isinstance(r, dict) else r for r in runs]    # the file has no head_sha, the folder is for exactly this head
        lines.append(qa_glue.ci_line(runs, ticket, head, run_id, finished_at))
    lines.append(_server_line(word, names, str(ticket), head, run_id, finished_at))      # made here from the first word: qa_glue.server_line fails only for npm_ci and tests:*
    lines = [x for x in lines if x is not None]
    if not lines:
        raise NotChecked("the run stamp is not usable")
    return lines, True


def _pr_head(row):
    pr = row.get("pr") if isinstance(row, dict) else None
    if isinstance(pr, bool) or not (isinstance(pr, int) and pr > 0 or isinstance(pr, str) and pr.isascii() and pr.isdigit() and int(pr) > 0):
        raise NotChecked("no PR number on the row")
    gs = row.get("gh_state")
    head = gs.get("head_sha") if isinstance(gs, dict) else None
    if not isinstance(head, str) or not SHA40.match(head):
        raise NotChecked("no full head sha on the row")
    return str(int(pr)), head


CLARK_REPO_NAME = "insyncalan/clark"


def repo_of(row, repo, clark_repo=None):
    """-> the checkout this row's git reads use: clark_repo for a row of insyncalan/clark when one is given, else repo"""
    gs = row.get("gh_state") if isinstance(row, dict) else None
    if clark_repo and isinstance(gs, dict) and gs.get("repo") == CLARK_REPO_NAME:
        return clark_repo
    return repo


def build_entry(ticket, row, body, runs, repo, merge_base, changed, base=None, now=None):      # now=None: the verdict age is NOT CHECKED (the CLI says so per ticket)
    pr, head = _pr_head(row)
    if not isinstance(body, str) or not body.strip():
        raise NotChecked("no ticket body")
    lines, valid = lines_of(_folder(runs, pr, head), str(ticket), pr, head, now)
    if base is None:
        try:
            base = merge_base(repo, head)
        except Exception as e:      # noqa: BLE001  a git failure is NOT CHECKED for this ticket
            raise NotChecked("the base could not be read (%s)" % type(e).__name__) from None
    if not isinstance(base, str) or not SHA40.match(base):
        raise NotChecked("the base is not a full sha")
    try:
        added = changed(repo, base, head)
    except Exception as e:      # noqa: BLE001
        raise NotChecked("the tests changed by the head could not be read (%s)" % type(e).__name__) from None
    if not isinstance(added, list) or not all(isinstance(x, str) and x for x in added):
        raise NotChecked("the tests changed by the head were not a list of names")
    step = {"head": head, "need": dict(NEED), "lines": lines}
    res = {"start": {"repo": repo, "head": head, "base": base, "verdict_heads": [head] if valid else [], "facts_verdict": bool(valid)},
           "named": {"body": body, "added": list(added)},
           "order": step, "apply": json.loads(json.dumps(step))}
    try:
        json.dumps(res, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise NotChecked("the entry cannot be written as json") from None
    return res


def _out_ok(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not os.path.isdir(os.path.dirname(path) or "."):
            raise NotChecked("REFUSED") from None
        return
    except OSError:
        raise NotChecked("REFUSED") from None
    if not stat.S_ISREG(st.st_mode):
        raise NotChecked("REFUSED")


def _write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".qa_facts_make.")
    try:
        data = text.encode("utf-8")
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def real_runner(pr, checkout, runs, timeout):
    r = subprocess.run(["bash", os.path.join(checkout, "tools", "qa_server", "qa_run.sh"), str(pr)], env=dict(os.environ, FACTS=runs), capture_output=True, timeout=timeout)
    return r.returncode


def _switch_ok(path):
    try:
        return bool(path) and stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def main(argv=None, out=print, kv_open=None, runner=None, merge_base=None, changed=None):
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bodies", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--clark-repo", help="a clark checkout: a row whose gh_state.repo is insyncalan/clark reads its base and its changed tests there (its head is not in --repo)")
    ap.add_argument("--runs", default=DEFAULT_RUNS)
    ap.add_argument("--out")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--base-file")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--live-file")
    ap.add_argument("--now", type=int, help="epoch seconds: with it the verdict.txt age rule (24 h, 60 s future) is applied; without it every ticket prints 'verdict age NOT CHECKED (no now given)'")
    ap.add_argument("--max-runs", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=1800)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.clark_repo is not None and (os.path.islink(a.clark_repo) or not os.path.isdir(a.clark_repo)):      # row 2423 AP4: before any row is read
        out("REFUSED: --clark-repo %s is not a folder (or is a link), nothing read" % _line(a.clark_repo))
        return 2
    if a.max_runs < 0 or a.timeout < 1:
        out("NOT CHECKED: --max-runs and --timeout must be positive numbers")
        return 2
    if a.run and not _switch_ok(a.live_file):
        out(LIVE_WORD)
        return 2
    if (a.write or a.run) and not a.out:
        out("NOT CHECKED: %s needs --out FILE, nothing done" % ("--write" if a.write else "--run"))
        return 2
    path = os.path.abspath(a.out) if a.out else None
    if path:
        try:
            _out_ok(path)
        except NotChecked:
            out("REFUSED: --out %s is not a regular file or a new file in an existing folder" % a.out)
            return 2
    try:
        bodies = _load_object(a.bodies, "bodies")
        bases = _load_object(a.base_file, "base") if a.base_file else {}
    except NotChecked as e:
        out("NOT CHECKED: %s, nothing written" % e)
        return 2
    runner = runner or real_runner
    merge_base = merge_base or qa_tick.git_merge_base
    changed = changed or exit_check.tests_changed
    kvl = (kv_open or (lambda: kv_ledger.cli_open("qa-facts-make")))()
    if kvl is None:
        return 2
    lock = None
    nc, res, started, age_nc = {}, {}, 0, []
    try:
        try:
            rows = kvl.rows()
            tickets, bad_rows = qa_tick._tickets(rows)
        except Exception as e:      # noqa: BLE001  the KV could not be read: one line, never a traceback
            out("NOT CHECKED: the KV rows could not be read (%s), nothing written" % type(e).__name__)
            return 2
        for x in bad_rows:
            out(x)
            nc["<row>"] = "bad row"
        if a.run:
            try:
                lock = os.open(path + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                out("NOT CHECKED: the lock %s.lock could not be taken (another pass runs?), no run started" % a.out)
                return 2
        for t in sorted(tickets, key=lambda x: (len(str(x)), str(x))):
            try:
                if not (str(t).isascii() and str(t).isdigit()):
                    raise NotChecked("the ticket id is not a row number, skipped")
                r = rows[t]
                if a.run and started < a.max_runs:
                    pr, head = _pr_head(r)
                    try:
                        lines_of(_folder(a.runs, pr, head), str(t), pr, head)
                    except NotChecked:
                        started += 1
                        out("started: qa_run.sh %s (ticket %s)" % (pr, t))
                        try:
                            rc = runner(pr, a.repo, a.runs, a.timeout)
                        except subprocess.TimeoutExpired:
                            raise NotChecked("qa_run.sh did not finish (timeout)") from None
                        except OSError as e:
                            raise NotChecked("qa_run.sh did not finish (%s)" % type(e).__name__) from None
                        if rc not in (0, 1, 2):
                            raise NotChecked("qa_run.sh did not finish (exit %s)" % rc)
                if not a.clark_repo and bases.get(t) is None and isinstance(r.get("gh_state"), dict) and r["gh_state"].get("repo") == CLARK_REPO_NAME:      # row 2423 AP2: its head is not in --repo, say why instead of a git failure
                    raise NotChecked("no --clark-repo was given: the head of a clark row is not in --repo")
                res[t] = build_entry(t, r, bodies.get(t), a.runs, repo_of(r, a.repo, a.clark_repo), merge_base, changed, bases.get(t), a.now)
                if a.now is None:
                    age_nc.append(str(t))
            except NotChecked as e:
                nc[str(t)] = str(e)
            except (ValueError, TypeError, RecursionError, AttributeError, KeyError) as e:
                nc[str(t)] = "the ticket could not be read (%s)" % type(e).__name__
        for t in sorted(nc, key=str):
            if t != "<row>":
                out("NOT CHECKED: ticket %s: %s" % (_line(t), _line(nc[t])))
        for t in age_nc:
            out("NOT CHECKED: ticket %s: verdict age NOT CHECKED (no now given)" % _line(t))      # never an age PASS; the entry is made, the age is not claimed
        if not a.write:
            for ln in json.dumps(res, indent=1, sort_keys=True, allow_nan=False).splitlines():
                out(ln)
            out("would write %d tickets" % len(res))
        else:
            try:
                _write_atomic(path, json.dumps(res, indent=1, sort_keys=True, allow_nan=False) + "\n")
                out("wrote %d tickets to %s" % (len(res), path))
            except OSError as e:
                out("NOT CHECKED: the facts file was not written (%s)" % type(e).__name__)
                nc["<out>"] = "not written"
        return 2 if nc else 0
    finally:
        if lock is not None:
            os.close(lock)
        kvl.close()


if __name__ == "__main__":
    sys.exit(main())
