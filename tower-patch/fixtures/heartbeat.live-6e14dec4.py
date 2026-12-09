#!/usr/bin/env python3
# Heartbeat of the essential scripts on the tower (Wanda 15-11). Read-only; run every minute from cron.
# Writes ~/www/live/heartbeat.json for the tower page (left rail, "Scripts"). Prints nothing.
import json, os, subprocess, time, urllib.request
H = os.path.expanduser("~"); now = time.time()
def unit(u):
    try: return subprocess.run(["systemctl", "is-active", u], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception: return "unknown"
def proc(pat):
    try: return subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True, timeout=5).returncode == 0
    except Exception: return False
def age(p):
    try: return (now - os.path.getmtime(os.path.expanduser(p))) / 60
    except Exception: return None
def http(url):
    try: return urllib.request.urlopen(url, timeout=4).status < 500
    except Exception as e: return getattr(e, "code", 0) in (401, 403, 404)
items = []
def add(name, state, detail): items.append({"name": name, "state": state, "detail": detail})
def svc(name, u):   # a unit that must be active
    a = unit(u); add(name, "ok" if a == "active" else "down", a)
def fresh(name, path, warn_min, down_min):   # a job proved alive by the age of its output
    m = age(path)
    if m is None: add(name, "down", "no output file"); return
    add(name, "ok" if m <= warn_min else "warn" if m <= down_min else "down", "output %d min old" % m)
def inbox_state(running, age_min):   # 22-11: ok if the job runs, whatever the output age; age is info text only
    if not running: return "down", "launchd job not running"
    return "ok", "running, last output %d min ago" % age_min
# 06-12 clark-plan #2124: every lead listener (wo-sub-<lead> on the lead's box), read over ssh with systemctl show.
LISTENERS = [("Cap", "cap", "100.119.173.43"), ("Hawkeye", "hawkeye", "100.86.53.6"), ("Stark", "stark", "100.91.174.60"), ("Parker", "parker", "100.94.209.68")]
def listener_word(load, active):   # -> (state, word). Never ok unless the unit exists and is active. load/active None = not checked.
    if load is None or active is None: return "warn", "not checked"
    if load == "not-found": return "warn", "no listener"
    return ("ok", "ok") if active == "active" else ("down", "down")
def parse_show(out):   # "LoadState=loaded\nActiveState=active" -> (load, active); anything else -> (None, None)
    kv = dict(l.split("=", 1) for l in (out or "").splitlines() if "=" in l)
    return kv.get("LoadState"), kv.get("ActiveState")
def listener_probe(leads):   # one ssh per box, all in parallel; returns {lead: (load, active)}
    K = H + "/.ssh/id_ed25519"; run = {}; res = {}
    for _n, lead, ip in leads:
        cmd = ["ssh", "-i", K, "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "StrictHostKeyChecking=accept-new", "creaite@" + ip,
               "systemctl show -p LoadState -p ActiveState wo-sub-" + lead]
        try: run[lead] = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except Exception: res[lead] = (None, None)
    t0 = time.time()
    for lead, pr in run.items():
        try: res[lead] = parse_show(pr.communicate(timeout=max(0.5, 7 - (time.time() - t0)))[0])
        except Exception: pr.kill(); res[lead] = (None, None)
    return res
svc("NATS bus", "nats")
svc("Pane collector", "tower-collector")
svc("Work-order pipeline", "wo-pipeline")
svc("Jarvis listener", "wo-sub-jarvis")
svc("Wanda listener", "wo-sub-wanda")
add("Tower page API", "ok" if http("http://127.0.0.1:8081/api/state") else "down", "answers on 8081" if http("http://127.0.0.1:8081/api/state") else "no answer on 8081")
add("Lead replies in", "ok" if proc("nats_in.py") else "down", "nats_in.py running" if proc("nats_in.py") else "not running")
add("Romanoff listener", "ok" if proc("nats_sub.py romanoff") else "down", "running" if proc("nats_sub.py romanoff") else "not running")
_lp = listener_probe(LISTENERS)
for _n, _lead, _ip in LISTENERS:
    _st, _wd = listener_word(*_lp.get(_lead, (None, None)))
    add(_n + " listener", _st, _wd + " (wo-sub-%s on %s)" % (_lead, _ip))
_w = age("~/wo/web/watch.json")   # 06-12: the collector reads panes only while the Tower page is open (watch.json under 3 min old); idle is not a fault
if _w is None or _w > 3: add("Pane reading (collector)", "ok", "idle: nobody watching the Tower page (watch.json %s min old)" % ("?" if _w is None else int(_w)))
else: fresh("Pane reading (collector)", "~/wo/web/state.json", 2, 10)
fresh("Rows truth (every 5 min)", "~/wo/state/rows.json", 8, 20)
fresh("Learning digest (every 15 min)", "~/wo/learn/digest.log", 25, 50)
if "#PAUSED-WANDA-2104" in subprocess.run(["crontab","-l"],capture_output=True,text=True).stdout:
    add("Board auto-fix (paused on purpose, Wanda 21:05)", "ok", "cron line #PAUSED-WANDA-2104; resumes after the skip list exists")
else:
    fresh("Board auto-fix (every 10 min)", "~/wo/state/board_autofix.jsonl", 15, 30)
fresh("Page data home/alerts (every 15 min)", "~/wo/web/data/home.json", 20, 40)
try:   # 01-12 one ledger = KV: no ledger.json copy; the check is a live KV read
    _r = subprocess.run([H + "/wo/venv/bin/python", H + "/wo/ledger.py", "list", "--json"], capture_output=True, text=True, timeout=30, cwd=H + "/wo")
    _n = len(json.loads(_r.stdout).get("rows") or []) if _r.returncode == 0 else 0
    add("Ledger (KV live read)", "ok" if _n else "down", "%d rows read from KV" % _n if _n else "KV read failed or empty")
except Exception: add("Ledger (KV live read)", "down", "KV read failed")
fresh("Ledger drift report (every 15 min)", "~/wo/state/ledger-drift.txt", 20, 40)  # Wanda 15-11
try:
    pt = json.load(open(os.path.expanduser("~/www/live/pr_titles.json"))); m = (now - pt["at"]) / 60
    if pt.get("error") or m > 25: add("PR titles carry a row", "down", "check not running" if not pt.get("error") else pt["error"])
    else: add("PR titles carry a row", "ok" if not pt["missing"] else "warn", "all %d open PRs" % pt["open"] if not pt["missing"] else "%d of %d missing: %s" % (len(pt["missing"]), pt["open"], ", ".join("#%d" % x["n"] for x in pt["missing"][:10])))
except Exception: add("PR titles carry a row", "down", "no reading")
# --- Hooks, scripts, sidecar, status records, claude version per box (Wanda 15-11). Read-only. ---
# One ssh per box, results cached 5 min in ~/wo/state/hb_boxes.json so a down box cannot slow the per-minute run.
BOXES = [("Tower", ""), ("Cap", "100.119.173.43"), ("Banner", "100.86.53.6"), ("Stark", "100.91.174.60")]
STATUS_EV = ["SessionStart", "Stop", "UserPromptSubmit", "SubagentStart", "SubagentStop", "PreToolUse", "PostToolUse", "Notification"]
WO_EV = ["SessionStart", "Stop", "UserPromptSubmit", "PreCompact", "SubagentStart", "SubagentStop"]
REMOTE = ("export PATH=$HOME/.local/bin:/usr/local/bin:$PATH; echo '##SET'; cat ~/.claude/settings.json 2>/dev/null; echo; echo '##MD5'; "
          "md5sum ~/wo/hooks/status_hook.py ~/wo/hooks/status_sidecar.py 2>/dev/null; echo '##PG'; "
          "(pgrep -f '[p]ython.*[s]tatus_sidecar.py' >/dev/null && echo yes || echo no); echo '##VER'; claude --version 2>/dev/null | head -1")
def parse_box(out):   # reduce a box's raw answer to facts; the settings text is never stored
    sec = {}; cur = None
    for ln in out.splitlines():
        if ln.startswith("##"): cur = ln[2:]; sec[cur] = []
        elif cur: sec[cur].append(ln)
    try: hk = json.loads("\n".join(sec.get("SET", [])) or "{}").get("hooks", {})
    except Exception: hk = {}
    def has(ev, f): return any(f in h.get("command", "") for g in hk.get(ev, []) for h in g.get("hooks", []))
    md5 = {}
    for ln in sec.get("MD5", []):
        x = ln.split()
        if len(x) == 2: md5[os.path.basename(x[1])] = x[0]
    return {"ok": True, "st": [e for e in STATUS_EV if has(e, "status_hook.py")], "wo": [e for e in WO_EV if has(e, "wo_hook.py")], "md5": md5,
            "side": (sec.get("PG") or ["no"])[0].strip() == "yes", "ver": ((sec.get("VER") or [""])[0].split() or [""])[0]}
def box_facts():
    cp = os.path.expanduser("~/wo/state/hb_boxes.json")
    try: cache = json.load(open(cp))
    except Exception: cache = {}
    K = H + "/.ssh/id_ed25519"; run = {}
    for n, ip in BOXES:
        if now - cache.get(n, {}).get("at", 0) < 300: continue
        cmd = ["bash", "-c", REMOTE] if not ip else ["ssh", "-i", K, "-o", "BatchMode=yes", "-o", "ConnectTimeout=4", "-o", "StrictHostKeyChecking=accept-new", "creaite@" + ip, REMOTE]
        try: run[n] = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except Exception: cache[n] = {"at": now, "d": {"ok": False}}
    t0 = time.time()
    for n, pr in run.items():
        try: out = pr.communicate(timeout=max(0.5, 7 - (time.time() - t0)))[0]; cache[n] = {"at": now, "d": parse_box(out) if "##SET" in out else {"ok": False}}
        except Exception:
            pr.kill(); cache[n] = {"at": now, "d": {"ok": False}}
    try: json.dump(cache, open(cp + ".tmp", "w")); os.replace(cp + ".tmp", cp)
    except Exception: pass
    return {n: cache.get(n, {}).get("d", {"ok": False}) for n, _ in BOXES}
def agent_records():   # last_heartbeat_ts per agent from KV AGENT_STATUS; credential read inside the helper, never printed
    code = ("import asyncio,nats,json,os\n"
            "async def m():\n u,_,w=open(os.path.expanduser('~/wo/nats.cred')).read().strip().partition(':')\n"
            " nc=await nats.connect('nats://100.65.54.105:4222',user=u,password=w,connect_timeout=3,max_reconnect_attempts=0)\n"
            " kv=await nc.jetstream().key_value('AGENT_STATUS'); o={}\n"
            " for k in await kv.keys():\n  try: d=json.loads((await kv.get(k)).value); o[k]=[d.get('last_heartbeat_ts'), d.get('open_wf_agents'), d.get('stale_wf_agents')]\n  except Exception: pass\n"
            " print(json.dumps(o)); await nc.close()\nasyncio.run(m())")
    try:
        r = subprocess.run([H + "/wo/venv/bin/python", "-c", code], capture_output=True, text=True, timeout=8)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception: return None
try:
    bf = box_facts(); tv = bf["Tower"]; tmd5 = tv.get("md5", {})
    for n, ip in BOXES:
        d = bf[n]
        if not d.get("ok"):
            for fam in ("Hooks on", "Hook files on", "Status sidecar on", "Claude version on"): add("%s %s" % (fam, n), "warn", "unreachable")
            continue
        miss = ["status " + e for e in STATUS_EV if e not in d["st"]] + ["wo " + e for e in WO_EV if e not in d["wo"]]
        tot = len(d["st"]) + len(d["wo"]); full = len(STATUS_EV) + len(WO_EV)
        add("Hooks on " + n, "ok" if not miss else "down", "%d/%d ok" % (tot, full) if not miss else "%d/%d, missing: %s" % (tot, full, ", ".join(miss[:3]) + (" +%d" % (len(miss) - 3) if len(miss) > 3 else "")))
        bad = [f for f in ("status_hook.py", "status_sidecar.py") if f not in d["md5"]]; diff = [f for f in ("status_hook.py", "status_sidecar.py") if f in d["md5"] and d["md5"][f] != tmd5.get(f)]
        add("Hook files on " + n, "down" if bad else "warn" if diff else "ok", ("missing " + ", ".join(bad)) if bad else ("differs from tower: " + ", ".join(diff)) if diff else "status_hook.py and status_sidecar.py match tower")
        add("Status sidecar on " + n, "ok" if d["side"] else "down", "running" if d["side"] else "not running")
        add("Claude version on " + n, "down" if not d["ver"] else "ok" if d["ver"] == tv.get("ver") else "warn", d["ver"] + (" (tower %s)" % tv.get("ver") if d["ver"] != tv.get("ver") else "") if d["ver"] else "claude not found")
except Exception as e:
    add("Box hook checks", "warn", "check failed: %s" % type(e).__name__)
recs = agent_records()
for lead in ("jarvis", "wanda", "cap", "banner", "stark"):
    nm = "Status record " + lead.capitalize()
    if recs is None: add(nm, "warn", "cannot read AGENT_STATUS")
    elif not isinstance(recs.get(lead), list) or not isinstance(recs[lead][0], (int, float)): add(nm, "down", "no record")
    else:
        a = now - recs[lead][0]; add(nm, "ok" if a <= 30 else "warn" if a <= 90 else "down", "heartbeat %d s old" % a)
        if lead in ("cap", "banner", "stark") and recs[lead][1] is not None:  # Wanda 15-11: workflow agents running, from the workflow journals via the sidecar
            add("Agents running " + lead.capitalize(), "ok", "%d workflow agents running (+%d silent over 15 min, counted as stale)" % (recs[lead][1], recs[lead][2] or 0))
# --- Mac-side jobs (Wanda 15-11): this Mac pushes ~/wo/state/mac_hb.json every 5 min (scripts/mac-jobs/mac_heartbeat.py). Freshness of the push and of each job. ---
try:
    mh = json.load(open(os.path.expanduser("~/wo/state/mac_hb.json"))); pm = (now - mh["at"]) / 60
    add("Mac heartbeat push (every 5 min)", "ok" if pm <= 8 else "warn" if pm <= 20 else "down", "push %d min old" % pm)
    if pm <= 20:
        j = mh["jobs"]["wanda_inbox"]; a_ = (j.get("age_s") or 0) / 60
        add("Mac: Wanda inbox stream", *inbox_state(j.get("running"), a_))  # 22-11 Wanda: judged by running, not output age (quiet periods are normal)
        # Mac infra guard removed 21-11 (Alan: guard only on tower); line dropped so it does not alarm
except Exception: add("Mac heartbeat push (every 5 min)", "warn", "no push yet: install mac_heartbeat.py on the Mac (REGISTER.md)")
# tracking: log every change of state and tell Jarvis once when something stays down 3 minutes (one line per incident)
def track(items, prev, now):   # state per item; "tell" = items down 3 runs (3 min) in a row and not yet told: once per incident
    cur = {}; tell = []; changes = []
    for i in items:
        p = prev.get(i["name"], {"state": "ok", "bad": 0, "told": False}); bad = p["bad"] + 1 if i["state"] == "down" else 0
        told = p["told"] if i["state"] == "down" else False
        if i["state"] != p["state"]: changes.append({"at": int(now), "name": i["name"], "from": p["state"], "to": i["state"], "detail": i["detail"]})
        if bad >= 3 and not told: tell.append(i); told = True
        cur[i["name"]] = {"state": i["state"], "bad": bad, "told": told}
    return cur, tell, changes
sp = os.path.expanduser("~/wo/state/heartbeat_state.json")
try: prev = json.load(open(sp))
except Exception: prev = {}
log = open(os.path.expanduser("~/wo/state/heartbeat_log.jsonl"), "a")
cur, tell, _ch = track(items, prev, now)
for c in _ch: log.write(json.dumps(c) + chr(10))
json.dump(cur, open(sp, "w")); log.close()
if tell:
    txt = "WANDA heartbeat: DOWN for 3 min: " + "; ".join("%s (%s)" % (i["name"], i["detail"]) for i in tell) + ". Tower page, Scripts block."
    try: subprocess.run(["python3", os.path.expanduser("~/wo/pipeline/wo.py"), "send", "--from", "wanda", "--lead", "jarvis", "--no-gh", txt], capture_output=True, text=True, timeout=40, cwd=os.path.expanduser("~/wo/pipeline"), env=dict(os.environ, TZ="Asia/Dubai"))
    except Exception: pass
out = {"at": int(now), "items": items, "bad": sum(i["state"] == "down" for i in items), "warn": sum(i["state"] == "warn" for i in items)}
p = os.path.expanduser("~/www/live/heartbeat.json"); open(p + ".tmp", "w").write(json.dumps(out)); os.replace(p + ".tmp", p)
