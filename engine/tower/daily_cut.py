#!/usr/bin/env python3
"""Daily release cut (Alan 17-11: a release every day from midnight Dubai; skip days with no user-visible item).

Reads the keeper snapshot ~/wo/state/keeper-snap-cut.json (no GitHub call: Dum-E / the Keeper is the only reader; a snapshot older than 15 min = NOT CHECKED, no cut). Dry run by default; --apply creates the branch release-vX.Y.N and the tag vX.Y.N-rc1
on the chosen commit. It never publishes: publishing stays Jarvis's step after the Ubuntu gate and the one macOS smoke run.

Rule:
  1. candidate = newest commit on main, committed at or before the cutoff (default: now), that is green: Tests and Scan
     both succeeded on that exact head.
  2. items = merged pull requests between the last release tag and the candidate. User-visible = the PR changes at least
     one file under src/clark/ (not tests) or clark.command. Tests, docs, .github and dev only = not user-visible.
  3. no user-visible item -> skip. 00:00 and 12:00 runs cut with 1 or more; an hourly run between them (--min 5) cuts at once when
     5 or more user-visible items are on a green head (Alan 17-11: minimum 5, take the opportunity).
  3b. --head-any (option D, Alan 18-11): candidate = newest main head, green not required; branch cut-vX.Y.N (the release-* name would start macOS); the Ubuntu gate runs on that branch.
  4. the version comes from state/train.json {"line":"1.3","next_patch":0}. Without that file: report only, no cut.
"""
import argparse, json, subprocess, sys, time, datetime as dt, os
sys.path.insert(0, os.path.expanduser('~/wo'))
import keeper_snap
try:
    import dume_client; DUME = dume_client.switch_on('daily_cut')   # Dum-E write side; OFF unless state/dume-switch.json says daily_cut true
except Exception: DUME = False

REPO = "insyncalan/clark"
STATE = os.path.expanduser("~/wo/state")


class NotChecked(RuntimeError):
    pass


def gh(path, method="GET", data=None):
    """No direct gh call (Alan 22-11: Dum-E is the only GitHub caller). A read is NOT CHECKED until the Dum-E read op is wired in."""
    raise NotChecked("NOT CHECKED: direct GitHub reads are off (Dum-E read op not wired here yet): " + path[:80])


def snapshot():
    """the Keeper's cut snapshot (releases, tags, main commits, push runs, compare, merged PRs since the base, user-visible flag per PR); older than 15 min or missing = NotChecked"""
    try:
        return keeper_snap.load("cut", parts=("cut",))
    except keeper_snap.NotChecked as e:
        raise NotChecked(str(e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--cutoff", help="ISO UTC time; default now")
    ap.add_argument("--head-any", action="store_true", help="option D (Alan 18-11): cut the newest main head even if main Tests are not green; the gate then runs on the branch cut-vX.Y.N")
    ap.add_argument("--no-send", action="store_true", help="print only: no message to Jarvis, no line in state/daily_cut.log")
    ap.add_argument("--min", type=int, default=1, help="least user-visible items to cut (scheduled 00:00/12:00 runs: 1; the hourly between-run: 5)")
    a = ap.parse_args()
    cutoff = a.cutoff or dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    # baseline = newest v1.3.x release/tag, numeric sort (20-11 fix); its commit is the last cut. All reads come from the Keeper snapshot (22-11).
    import re
    S = snapshot()
    names = list(S["releases"]) + list(S["tags"])
    found = {tuple(map(int, m.groups())) for n in names for m in [re.fullmatch(r"v(1)\.(3)\.(\d+)", n)] if m}
    base = max(found)
    last = "v%d.%d.%d" % base
    lc = os.path.join(STATE, "last_cut.json")
    override = None
    if os.path.exists(lc):   # a cut made but not yet published counts as the base, only if its version is newer than the newest tag
        j = json.load(open(lc))
        try:
            jv = tuple(map(int, j["version"].split(".")))
        except Exception:
            jv = ()
        if jv > base:
            override = j
    if S["last_tag"] != last or (override and S["last_sha"] != override["sha"]) or (not override and S["last"] != last):
        raise NotChecked("NOT CHECKED: the keeper snapshot was built for another base (%s, %s) than state now says (%s%s): run again after the next keeper run" % (S["last_tag"], S["last"], last, ", last_cut.json" if override else ""))
    last_sha, last, base_ver, since = S["last_sha"], S["last"], tuple(S["base_ver"]), S["since"]
    snap_at = time.strftime("%H:%M", time.gmtime(S["cut_at"] + 14400))
    out.append(f"last release {last} ({last_sha[:8]}); cutoff {cutoff}; keeper snapshot of {snap_at} Dubai")
    green = {}
    for hs, nm, concl in S["runs"]:
        green.setdefault(hs, {}).setdefault(nm, concl)
    commits = [c for c in S["commits"] if c["date"] <= cutoff]   # newest first, committed at or before the cutoff
    cand = None
    for c in commits:
        d = green.get(c["sha"], {})
        if a.head_any or (d.get("Tests") == "success" and d.get("Scan") == "success"):
            cand = c["sha"]
            break
    if not cand:
        out.append("NO GREEN COMMIT in the newest 60 commits before the cutoff: no cut. Not checked: older commits.")
        return report(out, False, nosend=a.no_send)
    out.append(f"candidate {cand[:8]} (" + ("newest commit before the cutoff, main green NOT required: the gate runs on the cut branch" if a.head_any else "newest commit before the cutoff with Tests and Scan green on that head") + ")")
    cm = S["compare"]
    if cand == last_sha or cm["status"] in ("identical", "behind"):
        out.append("candidate has nothing new since the last release: skip.")
        return report(out, False, nosend=a.no_send)
    if cand == cm["head"]:
        shas = set(cm["shas"])
    elif cand in cm["shas"]:
        shas = set(cm["shas"][:cm["shas"].index(cand) + 1])   # compare lists oldest first on a linear main: the commits up to the candidate
    else:
        raise NotChecked(f"NOT CHECKED: candidate {cand[:8]} is not in the snapshot's compare ({last_sha[:8]}...{cm['head'][:8]}); run again after the next keeper run")
    if cm["total_commits"] > 250:
        shas = set()   # beyond 250 commits fall back to dates, as before
    until = next(c["date"] for c in S["commits"] if c["sha"] == cand)
    prs = {}
    for p in S["merged"]:
        if since <= p["merged_at"] and (p.get("merge_sha") in shas if shas else p["merged_at"] <= until):   # the sha set is the upper bound (a squash commit is dated a second or two before merged_at)
            prs[p["n"]] = p["title"]
    miss = [n for n in prs if str(n) not in S["visible"]]
    if miss:
        raise NotChecked("NOT CHECKED: no user-visible flag in the snapshot for PRs " + ", ".join("#%d" % n for n in miss[:10]))
    vis = [n for n in sorted(prs) if S["visible"][str(n)]]
    out.append(f"{len(prs)} merged PRs since {last}; {len(vis)} user-visible: " + ", ".join(f"#{n}" for n in vis))
    if not vis or len(vis) < a.min:
        out.append(f"{len(vis)} user-visible, below this run's minimum {a.min}: no cut now.")
        return report(out, False, quiet=a.min > 1, nosend=a.no_send)
    tj = os.path.join(STATE, "train.json")
    if not os.path.exists(tj):
        out.append("no state/train.json (Jarvis creates it when the 1.3 train starts): would cut, but no version line is set. REPORT ONLY.")
        return report(out, True, nosend=a.no_send)
    t = json.load(open(tj))
    ver = "%d.%d.%d" % (base_ver[0], base_ver[1], base_ver[2] + 1)   # newest published patch + 1 (train.json no longer sets the patch)
    branch = f"cut-v{ver}" if a.head_any else f"release-v{ver}"
    rc = 1   # first free rc name: an earlier hand cut may already hold v{ver}-rc1 (18-11)
    taken = set(S["tags"]) | set(S["releases"])   # tag names from the snapshot (an rc made after the snapshot comes back from Dum-E as a conflict, nothing is moved)
    while f"v{ver}-rc{rc}" in taken:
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
        json.dump({"sha": cand, "version": ver}, open(lc, "w"))
        t["next_patch"] += 1
        json.dump(t, open(tj, "w"))
        out.append(f"DONE: branch and tag created. Next: Ubuntu gate on the branch, one macOS smoke run, publish (Jarvis).")
    else:
        out.append("dry run: nothing created.")
    return report(out, True, nosend=a.no_send)


def report(out, cut, quiet=False, nosend=False):
    txt = "DAILY CUT " + ("(cut possible) " if cut else "(no cut) ") + " | ".join(out)
    print(txt)
    if nosend:
        return
    os.makedirs(STATE, exist_ok=True)
    open(os.path.join(STATE, "daily_cut.log"), "a").write(dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat() + " " + txt + "\n")
    wo = os.path.expanduser("~/wo/pipeline/wo.py")
    if quiet:   # the hourly between-run says nothing when it does not cut
        return
    if os.path.exists(wo):
        subprocess.run(["python3", wo, "send", "--from", "wanda", "--lead", "jarvis", "--no-gh", txt[:900]],
                       cwd=os.path.dirname(wo), capture_output=True, timeout=60)


if __name__ == "__main__":
    try:
        main()
    except NotChecked as e:   # nothing readable: say so, write nothing, no message to Jarvis
        report(["last release unknown", str(e)], False, quiet=True, nosend="--no-send" in sys.argv)
