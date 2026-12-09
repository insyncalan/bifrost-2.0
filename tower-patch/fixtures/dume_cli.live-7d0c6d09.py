#!/usr/bin/env python3
"""dume: command line for sessions. Writes go to the Dum-E queue and wait for the result; reads come from the ledger (never GitHub).
  dume comment <n> --body TEXT|--body-file F [--repo plan|code]      dume label add|remove <n> L1,L2     dume close <n> [--reason completed|not_planned] [--comment TEXT]
  dume create --title T [--body TEXT|--body-file F] [--labels L1,L2] [--assignees A1,A2] [--repo plan|code] [--key OPID]   (issue.create: prints number and url; same --key never creates twice)
  dume edit-title <n> --title TEXT [--repo plan|code]   (WRITE op issue.title.edit, jarvis and wanda only; same title = noop; max 256; previous title kept as undo)
  dume reopen <n>   dume edit-body <n> --body-file F   dume project-add <n>   dume project-set --item ID --field ID --value V [--project 3]
  dume project-unarchive <n> [--project 3] [--dry-run]   (WRITE op project.item.unarchive, jarvis and wanda only; not archived = noop)
  dume project-archive <n> [--project 3] [--dry-run]   (WRITE op board.archive, jarvis and wanda only; already archived = noop; --dry-run reads the item, archives nothing)
  dume ref-create REF SHA [--repo code]   dume ref-delete REF --by jarvis|wanda   (WRITE op git.ref.delete: ONLY refs/tags/rehearsal-* or refs/heads/rehearsal-*; v* tags, main and real branches are refused; missing = noop)   dume batch --file steps.json   dume send --file REQUEST.json
  dume read <row...> [--wait N]   dume read-all-stage 0|1   (READ op: Dum-E fetches body+labels+state+ALL comments into the ledger store; then ticket_lint --row N)   dume body <row>   (stored text, no gh)
  dume branch push REPO BRANCH --bundle PATH-UNDER-~/wo/state --head FULL40SHA --by jarvis|wanda --reason T [--key K]   (25-11 WRITE op branch.push: plain push of a non-default clark branch from a bundle, never force; remote already at head = noop; retry needs a NEW --key)
  dume pr merge N --sha FULLSHA [--method squash|merge|rebase] [--subject T] [--row ROW]   dume pr create --head B [--base main] --title T [--body-file F] [--draft]   dume pr close N [--comment T]   dume pr ready N --by jarvis|wanda --reason T   (25-11 WRITE op pr.ready: open draft clark PR to ready for review, jarvis and wanda only; not a draft = noop; never undoes)   dume pr retarget N --base main --by jarvis|wanda   (25-11 WRITE op pr.retarget: base of an OPEN clark PR to main only, jarvis and wanda only; already main = noop; prints old and new base)   (default repo for pr/run: code)
  dume pr diff N   (READ op: head sha + files + patches via the shared transport; summary printed, full diff text stored: dume body prdiff.N)   dume git fetch REF [REF ...] [--sha FULLSHA (one REF only)] [--repo code]   (READ op: REF = branch or pull/N/head; fetched into the mirror dir)
  dume ledger release ROW 1.3.5|none | own ROW LEAD | correct ROW STAGE [--pin] --reason T | sizereason ROW (--reason T | --clear) | mirrorpr ROW | epic_split ROW --title 'Epic - N Features TEXT' --parts 12,13,14   (ledger decisions through Dum-E, writer = --by; same checks as ledger.py; give --key OPID to make a retry idempotent)
  dume project-items [--project 3]   (READ op, GET only: all items of project #N with their fields, paged; full list stored: dume body project.items.N; summary printed)   dume project-set ... [--clear]  (--clear = set the field empty)
  dume run-log RUN_ID [--job ID|NAME_PART] [--failed-only] [--full] [--repo code]   (READ op run.log, GET only: last 80 lines of each failed log step + failing test lines FAILED|ERROR|AssertionError, secrets masked, ~20 KB cap; prints JSON)
      --full: instead, save the WHOLE masked log of each chosen job on the tower in ~/wo/state/runlogs/RUN_ID/job-JOBID.log (repeat overwrites); prints per job: id, name, conclusion, path, bytes, lines, ok_lines, fail_lines (lines starting "OK " / "FAIL " after the timestamp); no log text
  dume workflow run FILE.yml --ref BRANCH [-f key=value ...] [--by jarvis|wanda]   (WRITE op workflow.run = POST actions/workflows/FILE/dispatches, jarvis and wanda only; prints JSON incl. the newest dispatch run)
  dume run jobs ID   (now also job id, html_url and steps)
  dume run rerun ID [--failed-only]   dume run cancel ID
  dume commit-files --base-sha SHA --branch release-vX.Y.Z --message-file /abs --file repo/path=/abs ... [--update] --by jarvis|wanda --key K   (WRITE op git.commit.files: ONE commit of <=8 allow-listed files on a NEW release branch via the Git Data API; refuses an existing ref unless --update: non-force fast-forward when the branch head equals base-sha)
  dume app get --slug SLUG --by jarvis|wanda   (READ op: GET /apps/SLUG, id/slug/name/owner only)
  dume ruleset raw [--ruleset-id N] --by jarvis|wanda   (READ op: the FULL ruleset JSON from GitHub: bypass_actors, every rule with parameters)
  dume ruleset get [--branches main,nightly]   (READ op: rulesets of clark with their required checks, effective rules per branch, classic protection)
  dume ruleset update (--remove A,B | --add A,B | --set A,B | --restore KEY) [--ruleset-id N | --ruleset-name NAME] [--dry-run] --reason TEXT [--key OPID] --by jarvis|wanda   (ONLY the required-check list of one ruleset; the reason is mandatory;
      the previous list is stored under the request key: undo = dume ruleset update --restore KEY --reason ...; --dry-run reads live and writes nothing)
  dume pr list [--n 20]   dume pr reviews N   (READ ops, GET only: newest N merged PRs; coderabbitai[bot] reviews of PR N, full text stored: dume body prreviews.N)
  dume run list [--workflow tests.yml] [--status queued|in_progress|completed|failure|success] [--branch main] [--event schedule] [--per-page 10] [--page N]   dume run jobs ID   dume run get ID   (READ ops, GET only; no --workflow = repo-wide list)
  dume pr list [--state open|closed|all] [--n N] [--max-pages 10] [--since ISO]   dume pr get N   dume commit checks SHA   dume comments list N [--since ISO] [--max-pages 10] [--repo plan|code]   (READ ops; full text stored: dume body pr.<repo>.N | prs.<repo>.<state> | comments.<repo>.N)
  dume timeline N [--n N] [--max-pages 10]   dume repo get   dume commit get TAG|BRANCH|SHA   dume pr get N [--reviews]   (reads4 READ ops; default repo plan, give --repo code for clark; timeline full rows: dume body timeline.<repo>.N)
  dume issue list [--labels a,b] [--match any|all] [--state open|closed|all] [--n N] [--max-pages 10]   dume release list [--n N]   dume release assets [--n N] [--max-pages N] (D7c: releases with body and asset metadata, no bytes)   dume commit list [--ref BRANCH] [--since ISO] [--until ISO] [--path P] [--n N]   dume pr search TEXT [--state open|closed|all] [--merged true|false] [--n N] [--max-pages 10]   (reads3 READ ops, default repo plan except pr; full rows stored: dume body issues.<repo>.<hash> | releases.<repo> | commits.<repo>.<hash> | prsearch.<repo>.<hash>)
  dume release create-draft --tag T --title X --notes-file F [--repo code]   dume release asset-upload --release-id N --file PATH [--name X] [--repo code]   (24-11 WRITE ops, jarvis and wanda only, DRAFT releases only; tag must exist, never creates or moves tags; upload prints asset id, size, sha256 and a download-back check; publish stays NOT covered)
  dume release-delete-draft --tag rehearsal-X --by jarvis|wanda [--repo code]   (WRITE op release.delete_draft: deletes the DRAFT release of a rehearsal- tag only; a published release is refused; none = noop)
  dume run-artifact RUN_ID --name NAME --by jarvis|wanda|parker [--repo code]   (READ op run.artifact.download: saves the artifact zip in the directory fixed by the consumer config, never a caller path; prints file, size, sha256)
  dume comment-edit COMMENT_ID --body TEXT|--body-file F [--repo plan|code]   (WRITE op, jarvis and wanda only: replaces the whole comment text; the previous text is stored)
  dume ledger.remove ROW --reason T --by NAME   (queued; remove a closed row or a row with a disposition: archive, CAS delete, offboard, log)   dume ledger dispose ROW KIND --ref R --reason T   (KIND superseded|not-planned|duplicate|shipped)   dume ledger setpr ROW PR --repo insyncalan/clark|insyncalan/bifrost-2.0 --reason T   (queued; the first PR of a row only, read live by the consumer)
  dume get <row>   dume list [stage]   (ledger reads)     dume result KEY   dume queue   dume ops
  common: --by NAME (default $DUME_BY, else hostname)  --key K  --reason TEXT  --wait SECONDS (default 60; 0 = do not wait)  --json
Exit: 0 done/noop/dry_run, 1 failed/conflict/invalid, 3 queued but no final result in time (it is NOT lost: dume result KEY)."""
import asyncio, json, os, subprocess, sys, time
_VPY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "venv", "bin", "python")
if __name__ == "__main__" and os.path.exists(_VPY) and not os.environ.get("DUME_REEXEC"):   # 22-11: system python has no nats: re-run with the tower venv python
    try: import nats  # noqa
    except ImportError: os.environ["DUME_REEXEC"] = "1"; os.execv(_VPY, [_VPY] + sys.argv)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dume_queue as Q
def opt(a, name, default=None):
    if name in a: i = a.index(name); v = a[i + 1]; del a[i:i + 2]; return v
    return default
def flag(a, name):
    if name in a: a.remove(name); return True
    return False
def text(a):
    b = opt(a, "--body"); f = opt(a, "--body-file")
    if f: b = sys.stdin.read() if f == "-" else open(f).read()
    return b
async def go(a):
    by = opt(a, "--by", os.environ.get("DUME_BY") or os.uname().nodename); key = opt(a, "--key"); reason = opt(a, "--reason", "") ; wait = float(opt(a, "--wait", "60")); js_out = flag(a, "--json")
    repo = opt(a, "--repo", "code" if a[:1] in (["pr"], ["run"], ["run-log"], ["ruleset"], ["workflow"], ["git"]) else "plan"); cmd = a.pop(0) if a else "ops"; req = None
    if cmd == "ops": print("allowed ops:", ", ".join(Q.OPS), "\nNOT covered: ref update/delete, branch delete, release publish, repo settings"); return 0
    if cmd in ("get", "list"):
        r = subprocess.run([sys.executable, os.path.dirname(os.path.abspath(__file__)) + "/ledger.py", cmd] + a, capture_output=True, text=True); print(r.stdout.strip() or r.stderr.strip()); return r.returncode
    if cmd == "body":
        r = subprocess.run([sys.executable, os.path.dirname(os.path.abspath(__file__)) + "/dume_store.py", "get", a[0]], capture_output=True, text=True); print(r.stdout.strip() or r.stderr.strip()); return r.returncode
    if cmd == "ledger.remove":   # row 2263: no local write any more; it is the queued `ledger remove ROW` (the consumer runs ledger_remove.run; a dry run or live is the consumer's mode, --apply is accepted and ignored)
        flag(a, "--apply"); cmd = "ledger"; a.insert(0, "remove")
    nc, js = await Q.connect()
    try:
        if cmd in ("read", "read-all-stage"):
            if cmd == "read": rows = [int(x.lstrip("#")) for x in a]
            else:
                import ledger; nc2, b = await ledger.kv(); L = await ledger.allrows(b); await nc2.close(); rows = sorted(r for r, d in L.items() if d.get("stage") == int(a[0]))
            if not rows: print("no rows"); return 1
            await Q.ensure_stream(js); nonce = str(time.time()); sent = []
            for i in range(0, len(rows), 10):   # 10 rows per request: a rate-limit hold redoes at most 10 rows
                ch = rows[i:i + 10]
                req = Q.request("issue.get" if len(ch) == 1 else "issue.get.many", repo, ch[0] if len(ch) == 1 else "", {} if len(ch) == 1 else dict(rows=ch), by, reason or "read op", (key + "-%d" % i) if key else None, nonce + "-%d" % i)
                await Q.publish(js, req); sent.append((ch, req["key"]))
            bad = 0; pend = 0
            for ch, k in sent:
                r = await Q.wait_result(js, k, wait) if wait > 0 else None
                if not r or r["status"] not in Q.FINAL + ("dry_run",): pend += 1; print("QUEUED %s key=%s (not lost: dume result %s)" % (ch, k, k)); continue
                d = r.get("detail") or {}; print("%s rows %s key=%s %s" % (r["status"].upper(), ch, k, json.dumps(d.get("errors") or d.get("error") or [x["row"] for x in d.get("rows", [])])[:300]))
                bad += r["status"] not in ("done", "noop", "dry_run")
            return 3 if pend else (1 if bad else 0)
        if cmd == "queue": print(json.dumps(await Q.queue_depth(js))); return 0
        if cmd == "result":
            r = await Q.get_result(js, a[0]); print(json.dumps(r) if r else "no result yet for " + a[0]); return 0 if r else 3
        if cmd == "comment": req = Q.request("issue.comment", repo, a[0], dict(body=text(a)), by, reason, key)
        elif cmd == "label": req = Q.request("issue.label." + a[0], repo, a[1], dict(labels=[x for x in a[2].split(",") if x]), by, reason, key)
        elif cmd == "close":
            c = opt(a, "--comment"); r = opt(a, "--reason-state", "completed")
            req = Q.request("issue.close", repo, a[0], dict(reason=r), by, reason, key)
            if c: req = Q.request("batch", repo, a[0], dict(steps=[dict(op="issue.comment", target=a[0], payload=dict(body=c)), dict(op="issue.close", target=a[0], payload=dict(reason=r))]), by, reason, key)
        elif cmd == "pr":
            sub = a.pop(0); js_out = js_out or sub in ("list", "reviews")
            if sub == "list":
                stt = opt(a, "--state"); mp = opt(a, "--max-pages"); nn = opt(a, "--n"); pl = dict(n=int(nn or "20")) if (nn or not stt) else {}
                if stt: pl["state"] = stt
                if mp: pl["max_pages"] = int(mp)
                sn = opt(a, "--since")   # 07-12: ISO time; the executor pages newest-updated first and reports complete:true
                if sn: pl["since"] = sn
                req = Q.request("pr.list", repo, "", pl, by, reason, key, nonce=str(time.time()))
            elif sub == "get": js_out = True; req = Q.request("pr.get", repo, a[0], {"reviews": True} if "--reviews" in a else {}, by, reason, key, nonce=str(time.time()))
            elif sub == "search":
                js_out = True; mg = opt(a, "--merged"); pl = {k: v for k, v in (("state", opt(a, "--state")), ("merged", None if mg is None else mg.lower() == "true"), ("n", int(opt(a, "--n", "0")) or None), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v is not None}
                pl["query"] = " ".join(a); req = Q.request("pr.search", repo, "", pl, by, reason, key, nonce=str(time.time()))
            elif sub == "reviews": req = Q.request("pr.reviews.get", repo, a[0], {}, by, reason, key, nonce=str(time.time()))
            elif sub == "merge":
                sha = opt(a, "--sha"); pl = dict(sha=sha, method=opt(a, "--method", "squash"))
                for fl, k in (("--subject", "subject"), ("--row", "row")):
                    v = opt(a, fl)
                    if v: pl[k] = int(v) if k == "row" else v
                req = Q.request("pr.merge", repo, a[0], pl, by, reason, key)
            elif sub == "create":
                dr = flag(a, "--draft"); req = Q.request("pr.create", repo, "", dict(head=opt(a, "--head"), base=opt(a, "--base", "main"), title=opt(a, "--title"), body=text(a) or "", draft=dr), by, reason, key)
            elif sub == "diff": js_out = True; req = Q.request("pr.diff", repo, a[0], {}, by, reason, key, nonce=str(time.time()))
            elif sub == "close": req = Q.request("pr.close", repo, a[0], {k: v for k, v in (("comment", opt(a, "--comment")),) if v}, by, reason, key)
            elif sub == "ready": req = Q.request("pr.ready", repo, a[0], {}, by, reason, key)
            elif sub == "retarget": req = Q.request("pr.retarget", repo, a[0], dict(base=opt(a, "--base") or ""), by, reason, key)
            else: print(__doc__); return 1
        elif cmd == "branch":   # 25-11: dume branch push REPO BRANCH --bundle PATH --head SHA --by jarvis|wanda   (WRITE op branch.push)
            if a.pop(0) != "push": print(__doc__); return 1
            rr = a.pop(0); br = a.pop(0); req = Q.request("branch.push", rr, br, dict(bundle=opt(a, "--bundle") or "", head=opt(a, "--head") or ""), by, reason, key, nonce=str(time.time()))   # new act each time unless --key is given
        elif cmd == "workflow":   # 24-11: dume workflow run FILE.yml --ref BRANCH [-f key=value ...]   (WRITE op workflow.run, jarvis and wanda only)
            sub = a.pop(0)
            if sub != "run": print(__doc__); return 1
            ins = {}
            while "-f" in a:
                kv = opt(a, "-f"); k, eq, v = kv.partition("=")
                if not eq: print("usage error: -f needs key=value"); return 1
                ins[k] = v
            wf = a.pop(0); js_out = True
            req = Q.request("workflow.run", repo, wf, dict(ref=opt(a, "--ref"), **(dict(inputs=ins) if ins else {})), by, reason, key, nonce=str(time.time()))
        elif cmd == "run-log":
            js_out = True; pl = {k: v for k, v in (("job", opt(a, "--job")), ("failed_only", True if flag(a, "--failed-only") else None), ("full", True if flag(a, "--full") else None)) if v is not None}
            req = Q.request("run.log", repo, a[0], pl, by, reason, key, nonce=str(time.time()))
        elif cmd == "ruleset":
            sub = a.pop(0); js_out = True
            if sub == "raw":
                v = opt(a, "--ruleset-id"); req = Q.request("ruleset.raw", repo, "", dict(ruleset_id=int(v)) if v is not None else {}, by, reason, key, nonce=str(time.time()))
            elif sub == "get": req = Q.request("ruleset.get", repo, "", dict(branches=[x for x in (opt(a, "--branches") or "main").split(",") if x]), by, reason, key, nonce=str(time.time()))
            elif sub == "update":
                pl = {}
                for fl, k in (("--set", "set"), ("--add", "add"), ("--remove", "remove")):
                    v = opt(a, fl)
                    if v is not None: pl[k] = [x for x in v.split(",") if x]
                for fl, k in (("--restore", "restore_key"), ("--ruleset-name", "ruleset_name")):
                    v = opt(a, fl)
                    if v is not None: pl[k] = v
                v = opt(a, "--ruleset-id")
                if v is not None: pl["ruleset_id"] = int(v)
                if flag(a, "--dry-run"): pl["dry_run"] = True
                req = Q.request("ruleset.update_required_checks", repo, "", pl, by, reason, key, nonce=str(time.time()))   # a new act each time unless --key is given (a dry run and the real apply need different keys)
            else: print(__doc__); return 1
        elif cmd == "git":
            if a.pop(0) != "fetch": print(__doc__); return 1
            sha = opt(a, "--sha"); rr = repo   # Wanda 26-11: git defaults to code; an explicit --repo plan now fetches clark-plan (it was silently mapped to code)
            if len(a) > 1: req = Q.request("git.fetch", rr, "", dict(refs=list(a)), by, reason, key, nonce=str(time.time()))   # several refs = ONE git fetch (max 120)
            else: req = Q.request("git.fetch", rr, "", dict(ref=a[0], **({"sha": sha} if sha else {})), by, reason, key, nonce=str(time.time()))
        elif cmd == "ledger":
            sub = a.pop(0); row = a.pop(0); pl = {}
            if sub == "release": pl = dict(release=a[0])
            elif sub == "own": pl = dict(owner=a[0])
            elif sub == "correct": pl = dict(stage=int(a[0]), pin=flag(a, "--pin"))
            elif sub == "sizereason" and flag(a, "--clear"): pl = dict(clear=True)   # sets size_reason to null; needs --by, no --reason
            elif sub == "epic_split":   # EPIC_SPLIT event (row 1726): title form and parts are checked by the validator
                try: pl = dict(title=opt(a, "--title", ""), parts=[int(x) for x in opt(a, "--parts", "").split(",") if x != ""])
                except ValueError: print("--parts must be sub-ticket numbers separated by commas"); return 1
            elif sub == "dispose": pl = dict(kind=a[0] if a else "", ref=opt(a, "--ref", ""))   # row 2263: ledger dispose ROW KIND --ref R --reason T
            elif sub == "setpr": pl = dict(pr=int(a[0]) if a else 0, repo=Q.REPOS.get(repo, repo), **({"replace_merged": True} if "--replace-merged" in a else {}))   # row 2264: ledger setpr ROW PR --repo insyncalan/clark|insyncalan/bifrost-2.0 --reason T (the repo default is the plan repo: the validator refuses it)
            elif sub == "create": pl = dict(title=opt(a, "--title", ""), src=opt(a, "--src", ""), by=by, **({"ts": int(opt(a, "--ts"))} if (opt(a, "--ts") or "").isdigit() else {}))   # row 2261: ledger create ROW --title T --src S [--ts N] --by feed-intake (only that requester is allowed)
            elif sub == "report": pl = dict(branch=opt(a, "--branch", ""), head=opt(a, "--head", ""), tests=opt(a, "--tests", ""), waiting_on=opt(a, "--waiting-on", ""))   # row 2275: ledger report ROW --branch B --head SHA --tests pass|fail|not_checked [--waiting-on T] --by NAME
            elif sub not in ("sizereason", "mirrorpr", "remove"): print(__doc__); return 1
            req = Q.request("ledger." + sub, "plan", row, pl, by, reason, key, nonce=str(time.time()))   # a new act each time unless --key is given
        elif cmd == "run":
            sub = a.pop(0); fo = flag(a, "--failed-only")
            if sub == "list": req = Q.request("run.list", repo, "", {k: v for k, v in (("workflow", opt(a, "--workflow")), ("branch", opt(a, "--branch")), ("event", opt(a, "--event")), ("created", opt(a, "--created")), ("status", opt(a, "--status")), ("page", int(opt(a, "--page", "0")) or None), ("per_page", int(opt(a, "--per-page", "10")))) if v}, by, reason, key, nonce=str(time.time()))
            elif sub == "get": js_out = True; req = Q.request("run.get", repo, a[0], {}, by, reason, key, nonce=str(time.time()))
            elif sub == "jobs": req = Q.request("run.jobs", repo, a[0], {}, by, reason, key, nonce=str(time.time()))
            else:
              if sub not in ("rerun", "cancel"): print(__doc__); return 1
              req = Q.request("run." + sub, repo, a[0], dict(failed_only=True) if fo else {}, by, reason, key, nonce=str(time.time()) if sub == "rerun" else "")   # a rerun is a new act each time
        elif cmd == "create":
            pl = dict(title=opt(a, "--title"), body=text(a) or "")
            for fl, k in (("--labels", "labels"), ("--assignees", "assignees")):
                v = opt(a, fl)
                if v: pl[k] = [x for x in v.split(",") if x]
            req = Q.request("issue.create", repo, "", pl, by, reason, key)
        elif cmd == "issue" and a[:1] == ["list"]:
            a.pop(0); js_out = True; labs = opt(a, "--labels"); pl = {k: v for k, v in (("labels", [x for x in labs.split(",") if x] if labs else None), ("labels_match", opt(a, "--match")), ("state", opt(a, "--state")), ("n", int(opt(a, "--n", "0")) or None), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}
            req = Q.request("issue.list", repo, "", pl, by, reason, key, nonce=str(time.time()))
        elif cmd == "timeline":   # dume timeline N [--n N] [--max-pages N]
            js_out = True; req = Q.request("issue.timeline", repo, a.pop(0), {k: v for k, v in (("n", int(opt(a, "--n", "0")) or None), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}, by, reason, key, nonce=str(time.time()))
        elif cmd == "app" and a[:1] == ["get"]:   # dume app get --slug SLUG --by wanda|jarvis (READ op, 24-11)
            a.pop(0); js_out = True; req = Q.request("app.get", repo, "", dict(slug=opt(a, "--slug") or ""), by, reason, key, nonce=str(time.time()))
        elif cmd == "commit-files":   # dume commit-files --base-sha SHA --branch release-vX.Y.Z --message-file /abs --file repo/path=/abs ... --by wanda|jarvis --key K (WRITE op git.commit.files, code repo, 24-11)
            fl = {}; upd = flag(a, "--update")   # 24-11: --update = non-force fast-forward of an existing release-vX.Y.Z branch from base-sha (its current head)
            while "--file" in a:
                kv = opt(a, "--file"); k, _, v = kv.partition("="); fl[k] = v
            req = Q.request("git.commit.files", "code", "", dict(base_sha=opt(a, "--base-sha"), branch=opt(a, "--branch"), message_file=opt(a, "--message-file"), files=fl, **(dict(update=True) if upd else {})), by, reason, key)
        elif cmd == "repo" and a[:1] == ["get"]:
            a.pop(0); js_out = True; req = Q.request("repo.get", repo, "", {}, by, reason, key, nonce=str(time.time()))
        elif cmd == "commit" and a[:1] == ["get"]:
            a.pop(0); js_out = True; req = Q.request("commit.get", repo, "", {"ref": a.pop(0)}, by, reason, key, nonce=str(time.time()))
        elif cmd == "release" and a[:1] == ["create-draft"]:   # dume release create-draft --tag T --title X --notes-file F [--prerelease] (WRITE, draft only, jarvis and wanda)
            a.pop(0); req = Q.request("release.create_draft", repo, "", dict(tag=opt(a, "--tag"), title=opt(a, "--title"), notes_file=opt(a, "--notes-file")), by, reason, key)
        elif cmd == "release" and a[:1] == ["asset-upload"]:   # dume release asset-upload --release-id N --file PATH [--name X] (WRITE, draft only, jarvis and wanda)
            a.pop(0); rid = opt(a, "--release-id"); req = Q.request("release.asset_upload", repo, "", {k: v for k, v in (("release_id", int(rid) if rid and rid.isdigit() else rid), ("file", opt(a, "--file")), ("name", opt(a, "--name"))) if v is not None}, by, reason, key)
        elif cmd == "release" and a[:1] == ["assets"]:
            a.pop(0); js_out = True; req = Q.request("release.assets", repo, "", {k: v for k, v in (("n", int(opt(a, "--n", "0")) or None), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}, by, reason, key, nonce=str(time.time()))
        elif cmd == "release" and a[:1] == ["list"]:
            a.pop(0); js_out = True; req = Q.request("release.list", repo, "", {k: v for k, v in (("n", int(opt(a, "--n", "0")) or None), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}, by, reason, key, nonce=str(time.time()))
        elif cmd == "commit" and a[:1] == ["list"]:
            a.pop(0); js_out = True; req = Q.request("commit.list", repo, "", {k: v for k, v in (("ref", opt(a, "--ref")), ("since", opt(a, "--since")), ("until", opt(a, "--until")), ("path", opt(a, "--path")), ("n", int(opt(a, "--n", "0")) or None), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}, by, reason, key, nonce=str(time.time()))
        elif cmd == "commit":
            if a.pop(0) != "checks": print(__doc__); return 1
            js_out = True; req = Q.request("commit.checks", "code" if repo == "plan" else repo, "", {k: v for k, v in (("sha", a[0]), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}, by, reason, key, nonce=str(time.time()))
        elif cmd == "comments":
            if a.pop(0) != "list": print(__doc__); return 1
            js_out = True; req = Q.request("issue.comments.list", repo, a.pop(0), {k: v for k, v in (("since", opt(a, "--since")), ("max_pages", int(opt(a, "--max-pages", "0")) or None)) if v}, by, reason, key, nonce=str(time.time()))
        elif cmd == "comment-edit": req = Q.request("issue.comment.edit", repo, a[0], dict(body=text(a)), by, reason, key)
        elif cmd == "reopen": req = Q.request("issue.reopen", repo, a[0], {}, by, reason, key)
        elif cmd == "edit-title": req = Q.request("issue.title.edit", repo, a[0], dict(title=opt(a, "--title")), by, reason, key)
        elif cmd == "edit-body": req = Q.request("issue.body.edit", repo, a[0], dict(body=text(a)), by, reason, key)
        elif cmd == "project-add": req = Q.request("project.item.add", repo, a[0], dict(project=int(opt(a, "--project", "3"))), by, reason, key)
        elif cmd == "project-archive": req = Q.request("board.archive", repo, a[0], dict(project=int(opt(a, "--project", "3")), **(dict(dry_run=True) if flag(a, "--dry-run") else {})), by, reason, key, nonce=str(time.time()))
        elif cmd == "project-unarchive": req = Q.request("project.item.unarchive", repo, a[0], dict(project=int(opt(a, "--project", "3")), **(dict(dry_run=True) if flag(a, "--dry-run") else {})), by, reason, key, nonce=str(time.time()))
        elif cmd == "project-set":
            clr = flag(a, "--clear"); req = Q.request("project.field.set", repo, "0", dict(project=int(opt(a, "--project", "3")), item_id=opt(a, "--item"), field_id=int(opt(a, "--field")), **(dict(clear=True) if clr else dict(value=opt(a, "--value")))), by, reason, key); req["target"] = "0"
        elif cmd == "project-items": js_out = True; req = Q.request("project.items.list", repo, "", dict(project=int(opt(a, "--project", "3"))), by, reason, key, nonce=str(time.time()))
        elif cmd == "ref-create": req = Q.request("git.ref.create", "code" if repo == "plan" else repo, "", dict(ref=a[0], sha=a[1]), by, reason, key)
        elif cmd == "ref-delete": req = Q.request("git.ref.delete", "code" if repo == "plan" else repo, "", dict(ref=a[0]), by, reason, key)
        elif cmd == "release-delete-draft": req = Q.request("release.delete_draft", "code" if repo == "plan" else repo, "", dict(tag=opt(a, "--tag")), by, reason, key)
        elif cmd == "run-artifact": js_out = True; req = Q.request("run.artifact.download", "code" if repo == "plan" else repo, a[0], dict(name=opt(a, "--name")), by, reason, key, nonce=str(time.time()))
        elif cmd == "batch": req = Q.request("batch", repo, "", dict(steps=json.load(open(opt(a, "--file")))), by, reason, key)
        elif cmd == "send": req = json.load(open(opt(a, "--file"))); req.setdefault("v", 1); req.setdefault("ts", int(__import__("time").time()))
        else: print(__doc__); return 1
        await Q.ensure_stream(js); dup = await Q.publish(js, req)
        if wait <= 0: print("QUEUED key=%s%s" % (req["key"], " (duplicate of an earlier send)" if dup else "")); return 3
        r = await Q.wait_result(js, req["key"], wait)
        if not r or (r["status"] not in Q.FINAL and r["status"] != "dry_run"):
            if r and r["status"] == Q.PENDING: print("%s key=%s: the GitHub change is DONE, the ledger step is retried with the same key until it succeeds (%s)" % (r["status"], req["key"], (r.get("detail") or {}).get("ledger_error", ""))); return 3
            print("QUEUED key=%s: no final result in %ss (held at a rate limit or consumer not running); not lost, check: dume result %s" % (req["key"], int(wait), req["key"])); return 3
        print(json.dumps(r) if js_out else "%s %s %s #%s (key %s)%s" % (r["status"].upper(), r["op"], r["repo"], r.get("target"), r["key"], "  [DRY RUN: nothing was written to GitHub]" if r["status"] == "dry_run" else "  " + ((r.get("detail") or {}).get("error") or "") + ("  #%s %s" % ((r.get("detail") or {}).get("number"), (r.get("detail") or {}).get("url")) if r["op"] == "issue.create" and r["status"] in ("done", "noop") else "")))
        return 0 if r["status"] in ("done", "noop", "dry_run") else 1
    except Q.Invalid as e: print("INVALID:", e); return 1
    finally: await nc.close()
if __name__ == "__main__":
    try: sys.exit(asyncio.run(go(sys.argv[1:])))
    except (IndexError, ValueError) as e: print("usage error:", e, "\n", __doc__); sys.exit(1)
