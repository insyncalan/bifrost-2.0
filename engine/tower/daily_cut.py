#!/usr/bin/env python3
"""Daily release cut (Alan 17-11: a release every day from midnight Dubai; skip days with no user-visible item).

Reads GitHub AT CUT TIME through the Dum-E READ ops release.list, commit.get, commit.list, run.list and pr.diff (the merged PRs come from the commit messages, 2295; Dum-E is the only GitHub caller; no Keeper snapshot, no 15-minute rule). Any read that fails, is incomplete or is truncated = NOT CHECKED, no cut. Dry run by default; --apply creates the branch release-vX.Y.N and the tag vX.Y.N-rc1
on the chosen commit. It never publishes: publishing stays Jarvis's step after the Ubuntu gate and the one macOS smoke run.

Rule:
  1. candidate = newest commit on main, committed at or before the cutoff (default: now), that is green: the Tests and Scan
     WORKFLOW runs (run.list, branch main) both succeeded on that exact head. Tests counts when its run was event push, schedule or
     workflow_dispatch (06-12: clark Tests no longer runs on push to main); Scan counts only as event push. The newest run of a name
     on a head wins, whatever its event: a failure newer than a success is not green, a missing Tests run is not green.
  2. items = merged pull requests between the last release tag and the candidate. User-visible = the PR changes at least
     one file under src/clark/ (not tests) or clark.command. Tests, docs, .github and dev only = not user-visible.
  3. no user-visible item -> skip. 00:00 and 12:00 runs cut with 1 or more; an hourly run between them (--min 5) cuts at once when
     5 or more user-visible items are on a green head (Alan 17-11: minimum 5, take the opportunity).
  3b. --head-any (option D, Alan 18-11): candidate = newest main head, green not required; branch cut-vX.Y.N (the release-* name would start macOS); the Ubuntu gate runs on that branch.
  4. the version comes from state/train.json {"line":"1.3","next_patch":0}. Without that file: report only, no cut.
"""
import argparse, json, re, subprocess, sys, time, datetime as dt, os
sys.path.insert(0, os.path.expanduser('~/wo'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import dume_client; DUME = dume_client.switch_on('daily_cut')   # Dum-E write side; OFF unless state/dume-switch.json says daily_cut true
except Exception: dume_client, DUME = None, False

REPO = "insyncalan/clark"
STATE = os.path.expanduser("~/wo/state")


class NotChecked(RuntimeError):
    pass


def gh(path, method="GET", data=None):
    """No direct gh call (Alan 22-11: Dum-E is the only GitHub caller). A read is NOT CHECKED until the Dum-E read op is wired in."""
    raise NotChecked("NOT CHECKED: direct GitHub reads are off (Dum-E read op not wired here yet): " + path[:80])


class ReadFailed(RuntimeError):
    """a Dum-E read that did not come back done (op, the whole reply)"""
    def __init__(self, op, res):
        super().__init__("%s: %s" % (op, str((res or {}).get("status"))))
        self.op, self.res = op, res or {}


class DumeReader:
    """the live reader: one Dum-E READ op per call (release.list, commit.get, commit.list work for insyncalan/clark and are refused for the shield repos; the requester 'daily_cut' needs the allow rule for release.list, commit.get, commit.list, run.list, pr.diff), asked as the cut's own requester; a fresh key each time (a read must not come from an old answer). Returns the reply's detail."""
    requester = "daily_cut"

    def read(self, op, target, payload):
        if dume_client is None:
            raise NotChecked("NOT CHECKED: dume_client is not importable here: no GitHub read possible")
        res = dume_client.send(op, "code", target, payload, self.requester, "daily_cut:rd:%s:%s:%d" % (op, target or "-", time.time_ns() // 1000), wait=90)
        if (res or {}).get("status") != "done" or not isinstance((res or {}).get("detail"), dict):
            raise ReadFailed(op, res)
        return res["detail"]


def user_visible(files):
    """a change is user-visible when it touches a file under src/clark/ (not in a tests folder, not a test_* file) or clark.command. Same as the Keeper's rule (keeper_snap.py:168) with ONE deliberate difference (the Head 19:49): a renamed file's previous_filename is checked too, so a file moved out of src/clark/ counts as user-visible (it changes the product)."""
    def one(path):
        parts = path.split("/")
        return path == "clark.command" or (path.startswith("src/clark/") and "tests" not in parts[:-1] and not parts[-1].startswith("test_"))
    return any(one(f) for f in files)


def rd(reader, op, target, payload):
    """a read; a failed one is NOT CHECKED with the op named"""
    try:
        return reader.read(op, target, payload)
    except ReadFailed as e:
        raise NotChecked("NOT CHECKED: the Dum-E read %s did not come back done (%s): no cut" % (op, str(e.res.get("status"))))


def tag_exists(reader, name):
    """commit.get on a tag name: done = it exists; failed with HTTP 422 = it does not; anything else = NOT CHECKED"""
    try:
        reader.read("commit.get", name, {"ref": name})
        return True
    except ReadFailed as e:
        err = str((e.res.get("detail") or {}).get("error") or "")
        if e.res.get("status") == "failed" and "422" in err:
            return False
        raise NotChecked("NOT CHECKED: could not tell whether tag %s exists (%s)" % (name, (err or str(e.res.get("status")))[:80]))


TESTS_EVENTS = ("push", "schedule", "workflow_dispatch")     # clark main: Tests runs on schedule and workflow_dispatch (06-12), older heads on push
SCAN_EVENTS = ("push",)
EVENTS = {"Tests": TESTS_EVENTS, "Scan": SCAN_EVENTS}


def main_runs(reader, since):
    """The workflow runs of main (events push, schedule, workflow_dispatch), read through run.list WITHOUT an event argument: the Dum-E run.list op takes branch, event (one value), status, per_page and page, so three event reads would cost three times the calls and pages, while one read of branch main returns all of them and the code keeps only the accepted (name, event) pairs (EVENTS). Read through run.list (the old script's 'Tests' and 'Scan' are WORKFLOW names, not check-run names: a main head has check_runs Argos + Scan and no 'Tests').
    -> {head_sha: {workflow name: conclusion or None}}, the newest run of a name winning. Pages go back until a run older than `since` is seen or a page is short; ten full pages that never reach it is NOT CHECKED."""
    per, got, seen_old = 100, {}, False
    for page in range(1, 11):
        d = rd(reader, "run.list", "", {"branch": "main", "per_page": per, "page": page})
        runs = d.get("runs")
        if not isinstance(runs, list):
            raise NotChecked("NOT CHECKED: run.list gave no runs list: no cut")
        for r in runs:
            if not isinstance(r, dict) or not isinstance(r.get("head_sha"), str) or not isinstance(r.get("name"), str):
                continue
            if r["name"] in EVENTS and r.get("event") not in EVENTS[r["name"]]:
                continue     # Tests on a pull_request or Scan on a schedule is not the main gate
            cur = got.setdefault(r["head_sha"], {})
            at = r.get("created_at") or ""
            if r["name"] not in cur or at >= cur[r["name"]][0]:
                cur[r["name"]] = (at, r.get("conclusion") if r.get("status") == "completed" else None)
            if at and at < since:
                seen_old = True
        if len(runs) < per or seen_old:
            return {h: {n: v[1] for n, v in names.items()} for h, names in got.items()}
    raise NotChecked("NOT CHECKED: run.list main pushes did not reach back to %s in 10 pages: no cut" % since)


def green(runs, sha):
    """Tests (push, schedule or workflow_dispatch) and Scan (push) workflow runs both completed with success on that exact head, the newest run of each name winning; a head without them is not green"""
    got = runs.get(sha) or {}
    return got.get("Tests") == "success" and got.get("Scan") == "success"


def prs_of_commits(commits, shas):
    """2295: {PR number: title} for the commits in `shas`, read from the first line of the commit message: a squash ends "(#N)", a merge commit starts "Merge pull request #N". A commit that names no PR adds none."""
    out = {}
    for c in commits:
        if c.get("sha") not in shas:
            continue
        msg = (c.get("message") or "").split("\n")[0].strip()
        m = re.search(r"\(#(\d+)\)\s*$", msg) or re.match(r"Merge pull request #(\d+)\b", msg)
        if m:
            out[int(m.group(1))] = msg
    return out


def shas_without_pr(commits, shas):
    """2295 AP2: the 8-character short shas of the commits in `shas` that name no PR in the first line, in the order of `commits`"""
    return [c["sha"][:8] for c in commits if c.get("sha") in shas and not prs_of_commits([c], shas)]


def commits_without_pr(commits, shas):
    """2295: how many of the commits in `shas` name no PR in the first line of their message (counted and printed by the cut, never silent)"""
    return len(shas_without_pr(commits, shas))


def main(argv=None, reader=None):
    global STATE
    reader = reader or DumeReader()
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", help="the state folder (last_cut.json, train.json, daily_cut.log, notifier.db); default ~/wo/state (row 2195: cut_run forwards its own --state)")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--version", help="X.Y.Z: cut exactly this version (Alan 30-11: 1.5.0); default newest published patch + 1")
    ap.add_argument("--cutoff", help="ISO UTC time; default now")
    ap.add_argument("--head-any", action="store_true", help="option D (Alan 18-11): cut the newest main head even if main Tests are not green; the gate then runs on the branch cut-vX.Y.N")
    ap.add_argument("--no-send", action="store_true", help="print only: no message to Jarvis, no line in state/daily_cut.log")
    ap.add_argument("--min", type=int, default=1, help="least user-visible items to cut (scheduled 00:00/12:00 runs: 1; the hourly between-run: 5)")
    a = ap.parse_args(argv)
    if a.state:
        STATE = os.path.abspath(a.state)
    cutoff = a.cutoff or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    import re
    # baseline = newest published release tag of any version line, numeric sort (20-11 fix, 2218); its commit is the last cut. Every read is live (Dum-E READ ops at cut time).
    rl = rd(reader, "release.list", "", {"n": 200, "max_pages": 5})
    if rl.get("complete") is not True:
        raise NotChecked("NOT CHECKED: release.list is not complete (count %s): no cut" % rl.get("count"))
    releases = rl.get("releases")
    if not isinstance(releases, list):
        raise NotChecked("NOT CHECKED: release.list gave no releases list: no cut")
    names, found, skipped = [], set(), 0
    for r in releases:
        if not isinstance(r, dict):
            raise NotChecked("NOT CHECKED: release.list has an entry that is not an object: no cut")
        if r.get("draft") is not False and r.get("draft") is not True:
            raise NotChecked("NOT CHECKED: release.list has an entry whose draft key is missing or not a boolean: no cut")
        if r["draft"]:
            continue
        if not isinstance(r.get("tag_name"), str):
            raise NotChecked("NOT CHECKED: release.list has a published release whose tag name is not a string: no cut")
        names.append(r["tag_name"])
        m = re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", r["tag_name"], re.ASCII)
        if m and not r.get("prerelease"):   # 2218: the newest published tag of any version line, by number; a prerelease or a name that is not a version is skipped and counted
            found.add(tuple(map(int, m.groups())))
        else:
            skipped += 1
    if not found:
        raise NotChecked("NOT CHECKED: no published version tag vX.Y.Z in release.list (%d skipped): no base" % skipped)
    base = max(found)
    last = "v%d.%d.%d" % base
    lc = os.path.join(STATE, "last_cut.json")
    override = None
    if os.path.exists(lc):   # a cut made but not yet published counts as the base, only if its version is newer than the newest published release
        with open(lc) as fh:
            j = json.load(fh)
        try:
            jv = tuple(map(int, j["version"].split(".")))
        except Exception:
            jv = ()
        if jv > base:
            override = j
    base_ver = tuple(map(int, override["version"].split("."))) if override else base
    last = "v%d.%d.%d" % base_ver
    ref = override["sha"] if override else last
    cm = rd(reader, "commit.get", ref, {"ref": ref})
    last_sha, since = cm.get("sha"), cm.get("committer_date") or cm.get("date")
    if not isinstance(last_sha, str) or not isinstance(since, str):
        raise NotChecked(f"NOT CHECKED: commit.get {ref} gave no sha or date: no cut")
    cl = rd(reader, "commit.list", "", {"ref": "main", "since": since, "until": cutoff, "n": 300, "max_pages": 10})
    if cl.get("truncated") or (cl.get("complete") is not True and (cl.get("rows_shown") or 0) < (cl.get("count") or 0)):
        raise NotChecked(f"NOT CHECKED: commit.list main since {since} is incomplete (count {cl.get('count')}, shown {cl.get('rows_shown')}): no cut")
    allc = cl.get("commits") or []
    ids = [c.get("sha") for c in allc]
    via = ""
    if last_sha not in ids and not override:   # 2294: a release tag points at the cut branch commit, never in main: the base is its first parent, which must be in main
        par = cm.get("parents")
        pa = par[0] if isinstance(par, list) and par else None
        if not isinstance(pa, str) or not re.fullmatch(r"[0-9a-f]{40}", pa, re.ASCII):
            raise NotChecked(f"NOT CHECKED: the last release commit {last_sha[:8]} ({last}) is not in commit.list main (newest main commit {str(ids[0])[:8] if ids else 'none listed'}; a squash, a branch tag or an older date) and its first parent is missing or not a 40 character sha: no cut")
        try:
            pm = rd(reader, "commit.get", pa, {"ref": pa})
        except NotChecked:
            raise NotChecked(f"NOT CHECKED: the first parent {pa[:8]} of the last release commit {last_sha[:8]} ({last}) could not be read: no cut")
        since = pm.get("committer_date") or pm.get("date")
        if pm.get("sha") != pa or not isinstance(since, str):
            raise NotChecked(f"NOT CHECKED: the first parent {pa[:8]} of the last release commit {last_sha[:8]} ({last}) gave no matching sha or date: no cut")
        cl = rd(reader, "commit.list", "", {"ref": "main", "since": since, "until": cutoff, "n": 300, "max_pages": 10})
        if cl.get("truncated") or (cl.get("complete") is not True and (cl.get("rows_shown") or 0) < (cl.get("count") or 0)):
            raise NotChecked(f"NOT CHECKED: commit.list main since {since} (the first parent of {last}) is incomplete (count {cl.get('count')}, shown {cl.get('rows_shown')}): no cut")
        allc = cl.get("commits") or []
        ids = [c.get("sha") for c in allc]
        if pa not in ids:
            raise NotChecked(f"NOT CHECKED: the first parent {pa[:8]} of the last release commit {last_sha[:8]} ({last}) is not in commit.list main since {since}: no cut")
        via = f"; tag commit {last_sha[:8]} is off main, base is its first parent {pa[:8]}"
        last_sha = pa
    if last_sha not in ids:
        raise NotChecked(f"NOT CHECKED: the last release commit {last_sha[:8]} ({last}) is not in commit.list main since {since} (newest main commit {str(ids[0])[:8] if ids else 'none listed'}; a squash, a branch tag or an older date): no cut")
    out.append(f"last release {last} ({cm['sha'][:8]}{via}; base from {'state/last_cut.json, a cut not yet published' if override else 'release.list'}); cutoff {cutoff}; read live from Dum-E at {time.strftime('%H:%M', time.gmtime(time.time() + 14400))} Dubai")
    commits = allc[:ids.index(last_sha)]   # newest first: the commits after the last release, at or before the cutoff
    if not commits:   # 2218: nothing on main after the base tag is a stated no cut, not a "no green commit"
        out.append(f"0 merged PRs since {last}; 0 user-visible: no commit on main after {last_sha[:8]}: no cut now.")
        return report(out, False, quiet=a.min > 1, nosend=a.no_send)
    cand = None
    runs = {} if a.head_any else main_runs(reader, since)
    for c in commits[:60]:
        if a.head_any or green(runs, c["sha"]):
            cand = c["sha"]
            break
    if not cand:
        out.append("NO GREEN COMMIT in the newest 60 commits before the cutoff: no cut. Not checked: older commits.")
        return report(out, False, nosend=a.no_send)
    out.append(f"candidate {cand[:8]} (" + ("newest commit before the cutoff, main green NOT required: the gate runs on the cut branch" if a.head_any else "newest commit before the cutoff with Tests and Scan green on that head") + ")")
    shas = {c["sha"] for c in commits[[c["sha"] for c in commits].index(cand):]}   # the commits after the last release up to the candidate
    prs = prs_of_commits(commits, shas)   # 2295: the merged PRs are the ones named by the commits after the base (squash "(#N)" or "Merge pull request #N"): commit.list is already checked complete above; pr.list closed ordered by updated_at cannot reach back when 1000+ closed PRs were touched in a day
    visible = {}
    for n in sorted(prs):
        d = rd(reader, "pr.diff", str(n), {})
        if d.get("truncated") or not isinstance(d.get("file_list"), list):
            raise NotChecked(f"NOT CHECKED: pr.diff #{n} is truncated or has no file list: no cut")
        visible[n] = user_visible([x for f in d["file_list"] for x in (f.get("filename"), f.get("previous_filename")) if x])
    vis = [n for n in sorted(prs) if visible[n]]
    nopr_shas = shas_without_pr(commits, shas)
    nopr = len(nopr_shas)
    nopr_txt = f"; {nopr} commits name no PR ({', '.join(nopr_shas[:5])}" + (", ..." if nopr > 5 else "") + ")"   # 2295 AP2: at most 5 short shas, one bounded line
    out.append(f"{len(prs)} merged PRs since {last}; {len(vis)} user-visible: " + ", ".join(f"#{n}" for n in vis) + (nopr_txt if nopr else ""))
    if not vis or len(vis) < a.min:
        out.append(f"{len(vis)} user-visible, below this run's minimum {a.min}: no cut now.")
        return report(out, False, quiet=a.min > 1, nosend=a.no_send)
    tj = os.path.join(STATE, "train.json")
    if not os.path.exists(tj):
        out.append("no state/train.json (Jarvis creates it when the 1.3 train starts): would cut, but no version line is set. REPORT ONLY.")
        return report(out, True, nosend=a.no_send)
    with open(tj) as fh:
        t = json.load(fh)
    ver = a.version or "%d.%d.%d" % (base_ver[0], base_ver[1], base_ver[2] + 1)   # newest published patch + 1 (train.json no longer sets the patch)
    branch = f"cut-v{ver}" if a.head_any else f"release-v{ver}"
    rc = 1   # first free rc name: an earlier hand cut may already hold v{ver}-rc1 (18-11)
    while f"v{ver}-rc{rc}" in names or tag_exists(reader, f"v{ver}-rc{rc}"):   # a tag that exists (commit.get done) is taken; 422 = free; anything else NOT CHECKED
        rc += 1
    out.append(f"would cut v{ver}: branch {branch} and tag v{ver}-rc{rc} on {cand[:8]}")
    if a.apply:
        if DUME:   # branch then tag as one ordered batch; Dum-E never moves or deletes a ref (a clash comes back as conflict). Key = version+commit: a re-run after a queued answer cannot cut twice.
            res = dume_client.send("batch", "code", "", {"steps": [{"op": "git.ref.create", "payload": {"ref": f"refs/heads/{branch}", "sha": cand}}, {"op": "git.ref.create", "payload": {"ref": f"refs/tags/v{ver}-rc{rc}", "sha": cand}}]}, "daily_cut", f"daily_cut:v{str(ver).replace('.', '-')}:{cand[:12]}", reason="daily cut", wait=60)
            if not dume_client.ok(res):
                out.append(f"NOT DONE: Dum-E answered {(res or {}).get('status')} for key daily_cut:v{str(ver).replace('.', '-')}:{cand[:12]} ({str((res or {}).get('detail'))[:120]}). State not changed; check: dume result daily_cut:v{str(ver).replace('.', '-')}:{cand[:12]}")
                return report(out, True, nosend=a.no_send)
        else:
            out.append("NOT DONE: the Dum-E switch for daily_cut is off; no direct gh write. State not changed.")
            return report(out, True, nosend=a.no_send)
        with open(lc, "w") as fh:
            json.dump({"sha": cand, "version": ver}, fh)
        t["next_patch"] += 1
        with open(tj, "w") as fh:
            json.dump(t, fh)
        out.append(f"DONE: branch and tag created. Next: Ubuntu gate on the branch, one macOS smoke run, publish (Jarvis).")
    else:
        out.append("dry run: nothing created.")
    return report(out, True, nosend=a.no_send)


def report(out, cut, quiet=False, nosend=False):
    txt = "DAILY CUT " + ("(cut possible) " if cut else "(no cut) ") + " | ".join(out)
    print(txt)
    if nosend:
        return
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "daily_cut.log"), "a") as fh:
            fh.write(dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat() + " " + txt + "\n")
    except OSError as x:   # 2218: a failed log write leaves the state as it was and is said, not a traceback
        print("DAILY CUT log not written: %s" % x)
    wo = os.path.expanduser("~/wo/pipeline/wo.py")
    if quiet:   # the hourly between-run says nothing when it does not cut
        return
    if os.path.exists(wo):
        subprocess.run(["python3", wo, "send", "--from", "wanda", "--lead", "jarvis", "--no-gh", txt[:900]],
                       cwd=os.path.dirname(wo), capture_output=True, timeout=60)


def alert_jarvis(reason, now=None, ticket="daily-cut", key="daily-cut"):
    """1792 AP5: the failed daily cut goes to Jarvis through the notifier: one ledger note, one message a day keyed by ticket and day (explicit key), not by the error text (the hourly run does not repeat it),
    a failed send (non-zero return, timeout, no wo.py) stays pending, is escalated and is tried again by the next run. -> the notifier result."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from bifrost import notifier
    wo = os.path.expanduser("~/wo/pipeline/wo.py")

    def sender(to, text, key):
        if not os.path.exists(wo):
            raise RuntimeError("wo.py missing")
        r = subprocess.run(["python3", wo, "send", "--from", "wanda", "--lead", to.lower(), "--no-gh", text[:900]],
                           cwd=os.path.dirname(wo), capture_output=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError("send returned %s" % r.returncode)
    os.makedirs(STATE, exist_ok=True)
    con = notifier.open_outbox(os.path.join(STATE, "notifier.db"))
    try:
        return notifier.notify(con, {"ticket": ticket, "reason": reason[:600], "lead": "Jarvis"}, int(now if now is not None else time.time()), sender,
                               deadline="before the next cut", key=key)
    finally:
        con.close()


def cli(argv=None, reader=None):
    try:
        main(argv, reader)
    except NotChecked as e:   # nothing readable: say so; 1792 AP5: one message a day to Jarvis through the notifier
        nosend = "--no-send" in (sys.argv[1:] if argv is None else argv)
        report(["last release unknown", str(e)], False, quiet=True, nosend=nosend)
        if not nosend:
            try:
                alert_jarvis(str(e))
            except Exception as x:
                print("DAILY CUT alert not sent: %s" % x)


if __name__ == "__main__":
    cli()
