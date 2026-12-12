#!/usr/bin/env python3
"""junit_producer_cron: the producer of FACTS/<ref>-<head8>/junit.xml for stage 2 heads (row 2290). One run per tick, dry by default.
  junit_producer_cron.py --print-cron --state-dir DIR [--python P] [--checkout C] [--bodies F] [--logs-dir D]     print the one cron line, install nothing
  junit_producer_cron.py [--bodies FILE] [--runs DIR] [--mirror DIR] [--apply]                                    pick ONE stage 2 row, print what it would run (--apply: run it)
--bodies absent: the body of the picked ticket is read from the Dum-E store (pickup_inputs.Live.doc, needs ~/wo or $BIFROST_WO). --bodies FILE: a plain {ticket: body} map or a v2 file {"version": 2, "bodies": {...}} (unwrapped). A body not read, not text or blank: NOT CHECKED, exit 2, nothing runs.
Per tick: the stage 2 rows (KV, the same reader as build_results) in ticket order; a row whose FACTS/<ref>-<head8>/junit.xml exists is skipped; the first other row is taken.  A row whose body gives no named tests ends NOT CHECKED: it is logged, skipped, and the next row is taken in the same tick (exit 2 only when no row is left).
It fetches the head into the Dum-E mirror (`dume git fetch pull/<N>/head --sha <head>`, waits at most 120 s, no gh call), writes RUNS/named/<ref>.txt from the DoD lines of the ticket body,
clones the head shallowly from the mirror to RUNS/work/<ref>-<head8>, runs tools/qa_server/qa_run.sh through `loadgate.sh -p 70` and a 900 s timeout with a clean environment, and removes the clone.
Output words: NOT STARTED (the load gate), NOT CHECKED (head not in the mirror, run failed, timed out), REFUSED (a row with a bad branch or head). Exit 0: a junit.xml exists, nothing to run, or NOT STARTED; a refused or no-head row is printed and skipped. Exit 2: a run failed or timed out, the head is not in the mirror, or a row is unreadable and no other row is left to run."""
import argparse
import datetime
import os
import re
import shlex
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(CHECKOUT, "engine"))
import build_progress_tick  # noqa: E402
import exit_facts  # noqa: E402
import exit_tick  # noqa: E402
from exit_tick import safe_line  # noqa: E402

DEFAULT_RUNS = "/home/creaite/bifrost2/qa-runs"
MIRROR_REPO = "insyncalan__bifrost-2.0.git"
REPO_MIRRORS = {"insyncalan/bifrost-2.0": MIRROR_REPO, "insyncalan/clark": "insyncalan__clark.git"}
BIFROST = "insyncalan/bifrost-2.0"
CLARK = "insyncalan/clark"      # gh_state_writer pops gh_state.repo for a clark row, so on the live cron a row with no repo is a clark row: cron_line passes --default-repo CLARK
MAIN_REF = "refs/mirror/heads/main"
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
PR_TEXT = re.compile(r"[1-9][0-9]{0,9}\Z")
GATE_PERCENT = "70"
GATE_WAIT = "300"
RUN_TIMEOUT = 900
FETCH_TIMEOUT = 120
GIT_TIMEOUT = 120
NOT_IN_MIRROR = "NOT CHECKED: head not in the mirror"
NO_CHANGED_TESTS = "NOT_CHECKED no changed tests"      # the qa_run.sh word (tools/qa_server/qa_run.sh)
SKIPPED = object()
RETRY_AFTER = 6 * 3600      # row 2323: seconds a row whose qa_run failed waits before it is tried again (one place, one line to change)
MARKER = "qa-failed"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
MARKER_LINE = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) exit \S+$")
CRON_TIME = "17,47 * * * *"
CLEAN_KEEP = ("PATH", "HOME")      # the whole child environment; QA_RUNS is added only when --runs is not the default folder


class Refused(Exception):
    pass


class NotChecked(Exception):
    pass


def real_run(argv, timeout, env=None):
    """(rc, text). rc 124 = timed out (the child and its group are killed)."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, start_new_session=True)
    except subprocess.TimeoutExpired:
        return 124, ""
    except OSError as e:
        return 127, type(e).__name__
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def child_env(runs):
    env = {k: os.environ[k] for k in CLEAN_KEEP if k in os.environ}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("HOME", os.path.expanduser("~"))
    if os.path.realpath(runs) != os.path.realpath(DEFAULT_RUNS):
        env["QA_RUNS"] = os.path.realpath(runs)
    return env


def cron_line(a):
    py = a.python or "python3"
    co = a.checkout or CHECKOUT
    st = a.state_dir
    logs = a.logs_dir or os.path.join(st, "logs")
    args = ["--default-repo", CLARK]
    if a.bodies:
        args += ["--bodies", a.bodies]
    if a.runs:
        args += ["--runs", a.runs]
    if a.mirror:
        args += ["--mirror", a.mirror]
    cmd = "flock -n %s timeout -k 10 2400 %s %s %s >> %s 2>&1" % (
        shlex.quote(os.path.join(st, "junit-producer-cron.lock")), shlex.quote(py), shlex.quote(os.path.join(co, "tools", "junit_producer_cron.py")),
        " ".join(shlex.quote(x) for x in args), shlex.quote(os.path.join(logs, "junit-producer-cron.out")))
    return ["# run once by hand: mkdir -p %s" % shlex.quote(logs), "%s %s" % (CRON_TIME, " ".join(cmd.split()))]


def ref_of(t, row):
    """-> (ref, pr or None, head). Raises Refused for a branch that is not row-<N> or a head that is not 40 hex, NotChecked for a row with no head."""
    gs = row.get("gh_state") if isinstance(row, dict) else None
    head = gs.get("head_sha") if isinstance(gs, dict) else None
    if isinstance(row, dict) and "branch" in row and row["branch"] != "row-%s" % t:
        raise Refused("REFUSED: ticket %s: the row's branch is not row-%s" % (t, t))
    if not isinstance(head, str) or not SHA40.match(head):
        if head is None:
            raise NotChecked("NOT CHECKED: ticket %s: no head on the row" % t)
        raise Refused("REFUSED: ticket %s: the head is not 40 hex" % t)
    pr = row.get("pr")
    pr = str(pr) if isinstance(pr, (int, str)) and not isinstance(pr, bool) else None
    if pr is not None and not PR_TEXT.match(pr):
        raise Refused("REFUSED: ticket %s: the pr is not a number" % t)
    return (pr if pr else "row-%s" % t), pr, head


def repo_of(t, row, default=BIFROST):
    """the repo of a row: gh_state.repo, absent = `default` (the cron line passes --default-repo clark: gh_state_writer drops the key for a clark row; a caller that passes nothing keeps the old bifrost behaviour). A value that is not a known repo: NotChecked."""
    gs = row.get("gh_state") if isinstance(row, dict) else None
    repo = gs.get("repo", default) if isinstance(gs, dict) else default
    if not isinstance(repo, str) or repo not in REPO_MIRRORS:
        raise NotChecked("NOT CHECKED: ticket %s: the row's repo is not one of %s (%s), skipped" % (t, " or ".join(REPO_MIRRORS), safe_line(repr(repo))))
    return repo


def facts_dir(runs, ref, head):
    return os.path.join(runs, "facts", "%s-%s" % (ref, head[:8]))


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def marker_failed_at(fd):
    """row 2323: -> (None, None) when the facts folder has no qa-failed marker; (time, None) for a readable marker; (None, "unreadable") for one with no readable UTC time on its first line."""
    m = os.path.join(fd, MARKER)
    if not os.path.lexists(m):
        return None, None
    try:
        with open(m, encoding="utf-8", errors="replace") as f:
            first = f.readline().rstrip("\n")
        hit = MARKER_LINE.match(first)
        t = datetime.datetime.strptime(hit.group(1), TIME_FORMAT).replace(tzinfo=datetime.timezone.utc)
    except (OSError, ValueError, AttributeError):
        return None, "unreadable"
    return t, None


def write_marker(fd, code, out):
    """row 2323: the qa-failed marker, ONE line `<UTC time> exit <code>`, written whole to a temp name and renamed. A write that fails is a NOT CHECKED line, never a crash."""
    try:
        os.makedirs(fd, exist_ok=True)
        tmp = os.path.join(fd, MARKER + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("%s exit %s\n" % (utcnow().strftime(TIME_FORMAT), code))
        os.replace(tmp, os.path.join(fd, MARKER))
    except OSError as e:
        out("NOT CHECKED: qa-failed marker not written (%s)" % safe_line(str(e)))


def pick(tickets, rows, runs, out, default_repo=BIFROST):
    """-> the list of (t, ref, pr, head) with no junit.xml yet, in ticket order (empty: none). Prints one line per refused or unusable row; counts the rest."""
    cands = []
    for t in tickets:
        try:
            ref, pr, head = ref_of(t, rows[t])
            repo_of(t, rows[t], default_repo)
        except (Refused, NotChecked) as e:
            out(str(e))
            continue
        if os.path.lexists(os.path.join(facts_dir(runs, ref, head), "junit.xml")):
            continue
        failed, bad = marker_failed_at(facts_dir(runs, ref, head))
        if bad:
            out("NOT CHECKED: ticket %s: qa-failed marker unreadable, the row is tried again" % t)
        elif failed is not None and (utcnow() - failed).total_seconds() < RETRY_AFTER and failed <= utcnow():
            out("NOT CHECKED: ticket %s: qa_run failed at %s, retry after %s" % (t, failed.strftime(TIME_FORMAT), (failed + datetime.timedelta(seconds=RETRY_AFTER)).strftime(TIME_FORMAT)))
            continue
        cands.append((t, ref, pr, head))
    if cands:
        out("candidates=%d run=1 left=%d" % (len(cands), len(cands) - 1))
    return cands


def mirror_git(mirror, repo=BIFROST):
    return os.path.join(mirror or os.environ.get("DUME_MIRROR") or os.path.expanduser("~/wo/mirror"), REPO_MIRRORS[repo])


def has_commit(gd, sha, run):
    rc, _ = run(["git", "--git-dir", gd, "cat-file", "-e", sha + "^{commit}"], GIT_TIMEOUT)
    return rc == 0


def write_named(runs, ref, body, out=None):
    """RUNS/named/<ref>.txt: the DoD tests of the body, one per line, once each (exit_facts._named). Atomic."""
    un = []
    tests = exit_facts._named(body, un)
    for u in un:      # a skipped DoD line is UNCHECKED: logged, never written as a named test
        if out:
            out("UNCHECKED: ref %s: DoD line skipped (%s): %s" % (ref, u["why"], u["id"]))
    d = os.path.join(runs, "named")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, ref + ".txt")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(tests) + "\n")
    os.replace(tmp, path)
    return path


def body_of(a, t):
    """the body of ticket t: from the --bodies map (a.bodies_map, a dict), else from the Dum-E store (a.store.doc(t), the reader of pickup_inputs). Not text or blank: NotChecked."""
    m = getattr(a, "bodies_map", None)
    if m is not None:
        if getattr(a, "bodies_why", None):
            raise NotChecked(a.bodies_why)
        body = m[t]
    else:
        try:
            doc = a.store.doc(t)
        except Exception as e:      # noqa: BLE001
            raise NotChecked("the store read failed (%s)" % type(e).__name__)
        if not isinstance(doc, dict):
            raise NotChecked("no store copy")
        body = doc.get("body")
    if not isinstance(body, str) or not body.strip():
        raise NotChecked("the body is not text or is blank")
    return body


def unwrap(data):
    """the --bodies json -> (map, why). A v2 file {"version": 2, "bodies": {...}} gives its bodies; a plain {ticket: body} map is returned as is. why = text when a v2 file holds no bodies object."""
    if "version" in data:
        b = data.get("bodies")
        if data.get("version") == 2 and isinstance(b, dict):
            return b, None
        return {}, "the bodies file is not a v2 file with a bodies object"
    return data, None


def live_store():
    import pickup_inputs
    return pickup_inputs.Live()


def tick(a, rows, out, run=real_run):
    """one tick over rows {ticket: KV row} and bodies a.bodies_map. -> exit code."""
    from build_progress_tick import stage_2
    runs = a.runs or DEFAULT_RUNS
    nc = []
    tickets = stage_2(rows, nc)
    for n in nc:
        out(n)
    default_repo = getattr(a, "default_repo", BIFROST)
    cands = pick(tickets, rows, runs, out, default_repo)
    if not cands:
        out("junit-producer-cron: nothing to run")
        return 2 if nc else 0
    if not a.apply:
        t, ref, pr, head = cands[0]
        repo = repo_of(t, rows[t], default_repo)
        work = os.path.join(runs, "work", "%s-%s" % (ref, head[:8]))
        gate = os.path.join(HERE, "qa_server", "loadgate.sh")
        qa = os.path.join(HERE, "qa_server", "qa_run.sh")
        out("dry: would fetch pull/%s/head --sha %s from %s, clone it to %s, run bash %s -p %s -- timeout %d bash %s --repo %s --head %s --base <mirror main>; nothing run"
            % (pr, head, repo, work, gate, GATE_PERCENT, RUN_TIMEOUT, qa, work, head))
        return 0
    for c in cands:         # a row that ends NOT CHECKED (no body, no named tests; head not in the mirror; or qa_run: no changed tests) is logged and skipped; the next row is taken in the same tick
        try:
            write_named(runs, c[1], body_of(a, c[0]), out)
        except (KeyError, exit_facts.NotChecked, NotChecked) as e:
            out("NOT CHECKED: ticket %s: no named tests (%s), skipped" % (c[0], e if isinstance(e, (exit_facts.NotChecked, NotChecked)) else "no body"))
            continue
        rc = run_row(a, c, rows, runs, default_repo, out, run)
        if rc is not SKIPPED:
            return rc
    return 2


def run_row(a, c, rows, runs, default_repo, out, run):
    """fetch, check the mirror and run the chosen row. -> the exit code, or SKIPPED when the head is not in the mirror (row 2330) or qa_run says it has no changed test."""
    t, ref, pr, head = c
    name = "%s-%s" % (ref, head[:8])
    repo = repo_of(t, rows[t], default_repo)
    gd = mirror_git(a.mirror, repo)
    gate = os.path.join(HERE, "qa_server", "loadgate.sh")
    qa = os.path.join(HERE, "qa_server", "qa_run.sh")
    work = os.path.join(runs, "work", name)
    if pr is not None:
        argv = ["dume", "git", "fetch", "pull/%s/head" % pr, "--sha", head]
        if repo == CLARK:      # Dum-E takes only its own repos (dume_queue.REPOS): clark is its word "code"
            argv += ["--repo", "code"]
        else:      # row 2324: a bifrost head goes to the bifrost mirror only when the fetch names the repo; Dum-E refuses the short word "bifrost", it takes the full name (dume_queue.READ_ONLY_REPOS)
            argv += ["--repo", BIFROST]
        rc, _ = run(argv, FETCH_TIMEOUT)
        if rc != 0:
            out("%s (ticket %s)" % (NOT_IN_MIRROR, t))
            return SKIPPED      # row 2330: one row whose head cannot be fetched must not stall the tick; the next row is taken, this one is taken again next tick
    if not os.path.isdir(gd) or not has_commit(gd, head, run):
        out("%s (ticket %s)" % (NOT_IN_MIRROR, t))
        return SKIPPED
    rc, base = run(["git", "--git-dir", gd, "rev-parse", "--verify", MAIN_REF + "^{commit}"], GIT_TIMEOUT)
    base = base.strip()
    if rc != 0 or not SHA40.match(base):
        out("NOT CHECKED: ticket %s: the mirror holds no main head" % t)
        return 2
    shutil.rmtree(work, ignore_errors=True)
    try:
        return run_one(t, ref, head, base, gd, work, runs, gate, qa, out, run)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_one(t, ref, head, base, gd, work, runs, gate, qa, out, run):
    os.makedirs(work)
    up = "git -c uploadpack.allowAnySHA1InWant=true upload-pack"
    url = "file://" + gd
    steps = [["git", "-C", work, "init", "-q"],
             ["git", "-C", work, "fetch", "-q", "--upload-pack", up, url, head],
             ["git", "-C", work, "checkout", "-q", "--detach", head],
             ["git", "-C", work, "fetch", "-q", "--upload-pack", up, url, base]]      # row 2127: history kept (it was --depth 1): qa_run needs the merge-base of head and base, two shallow tips have none and it ended exit 2 with no junit.xml
    for s in steps:
        rc, _ = run(s, GIT_TIMEOUT)
        if rc != 0:
            out("NOT CHECKED: ticket %s: the shallow clone failed" % t)
            write_marker(facts_dir(runs, ref, head), "clone", out)
            return 2
    fd = facts_dir(runs, ref, head)
    argv = ["bash", gate, "-p", GATE_PERCENT, "-w", GATE_WAIT, "--", "timeout", "-k", "10", str(RUN_TIMEOUT), "bash", qa, "--repo", work, "--head", head, "--base", base, "--ref", ref]
    rc, text = run(argv, RUN_TIMEOUT + 60, child_env(runs))
    if rc == 75:
        out("NOT STARTED: ticket %s: over the load gate (-p %s), next tick tries again" % (t, GATE_PERCENT))
        return 0
    j = os.path.join(fd, "junit.xml")
    if rc == 2 and NO_CHANGED_TESTS in text and not os.path.lexists(j):      # a head already in main adds no test: skip the row, never stall the tick
        out("NOT CHECKED: ticket %s: no changed tests (qa_run: nothing to run for this head), skipped" % t)
        return SKIPPED
    if rc in (124, 137):
        for f in (j, j + ".tmp"):
            if os.path.lexists(f):
                os.remove(f)
        out("NOT CHECKED: ticket %s: the run timed out after %d s, no junit.xml" % (t, RUN_TIMEOUT))
        write_marker(fd, "timeout", out)
        return 2
    if os.path.isfile(j) and not os.path.lexists(j + ".tmp"):
        out("junit-producer-cron: ticket %s %s junit.xml written" % (t, os.path.basename(fd)))
        return 0
    for f in (j, j + ".tmp"):
        if os.path.lexists(f):
            os.remove(f)
    out("NOT CHECKED: ticket %s: no junit.xml (qa_run exit %s)" % (t, rc))
    write_marker(fd, rc, out)
    return 2


def main(argv=None, reader=None, out=print, run=real_run, store=None):
    raw, out = out, (lambda x: raw(safe_line(x)))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for f in ("bodies", "runs", "mirror", "state-dir", "python", "checkout", "logs-dir"):
        ap.add_argument("--" + f)
    ap.add_argument("--default-repo", default=BIFROST, choices=sorted(REPO_MIRRORS))      # the repo of a row whose gh_state has no repo key
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    try:
        a = ap.parse_args(argv)
        if a.print_cron and not a.state_dir:
            ap.error("--print-cron needs --state-dir")
    except SystemExit as e:
        return 0 if e.code in (None, 0) else 2
    if a.print_cron:
        for ln in cron_line(a):
            out(ln)
        return 0
    try:
        a.bodies_map, a.bodies_why, a.store = None, None, store
        if a.bodies:
            bodies = exit_tick._load(a.bodies)
            if not isinstance(bodies, dict):
                raise ValueError("the bodies file must hold a json object")
            a.bodies_map, a.bodies_why = unwrap(bodies)
        elif a.store is None and a.apply:
            a.store = live_store()
        got = (reader or build_progress_tick.live_reader)()
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and isinstance(got[0], dict)):
            raise ValueError("KV answered a wrong shape")
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: junit-producer-cron: inputs not read (%s)" % type(e).__name__)
        return 2
    try:
        return tick(a, got[0], out, run)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: junit-producer-cron crashed (%s), nothing more done" % type(e).__name__)
        return 2


if __name__ == "__main__":
    sys.exit(main())
