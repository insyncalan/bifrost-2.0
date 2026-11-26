#!/usr/bin/env python3
"""dume_watch.py (Wanda 23-11, Alan ~14:40: nothing alerts on Dum-E failures). Stdlib only (the pending check imports dume_queue/nats when run under venv/bin/python).
Checks: (1) failed/refused requests in state/dume-audit.jsonl in the last 10 min, (2) consumer process dead, (3) queue pending >0 for 10 min, (4) ledger sync older than 10 min.
Any NEW finding -> ONE message to Wanda (wo.py send --lead wanda --from dume-watch). Same finding is alerted once. Writes state/dume_watch.json. --dry-run: no message, state file not changed.
Prints no secrets. Audit 'at' is Dubai time (UTC+4); the tower clock is UTC. A check that cannot run is listed in not_checked, never counted as ok."""
import json, os, subprocess, sys, time, asyncio
HERE = os.path.dirname(os.path.abspath(__file__)); ST = os.path.join(HERE, "state")
OUT = os.path.join(ST, "dume_watch.json"); AUDIT = os.path.join(ST, "dume-audit.jsonl")
WIN = 600; DRY = "--dry-run" in sys.argv
now = time.time()

def load():
    try: return json.load(open(OUT))
    except Exception: return {}
prev = load(); findings = []; not_checked = []

def parse_dubai(s):
    return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S")) if False else __import__("calendar").timegm(time.strptime(s, "%Y-%m-%d %H:%M:%S")) - 4 * 3600

# 1) failed / refused requests, last 10 minutes
try:
    lines = open(AUDIT).read().splitlines()[-3000:]
    for l in lines:
        try: r = json.loads(l)
        except Exception: continue
        st = str(r.get("status", ""))
        if st != "failed" and "refus" not in st: continue
        try: t = parse_dubai(r["at"])
        except Exception: continue
        if now - t > WIN: continue
        findings.append(dict(id="fail:%s:%s" % (r.get("key", r["at"]), r["at"]), what="%s %s %s #%s by %s: %s" % (st, r.get("op"), r.get("repo"), r.get("target"), r.get("requester"), str(r.get("err", ""))[:140])))
except Exception as e: not_checked.append("audit: %s" % str(e)[:80])

# 2) consumer process dead (it runs 50 s of every 60 s: look for up to 15 s before calling it dead)
alive = False
for i in range(4):
    p = subprocess.run(["pgrep", "-f", "dume_consumer.py loop"], capture_output=True, text=True)
    # pgrep -f also matches the sh -c wrapper; any hit means the cron job is running
    if p.stdout.strip(): alive = True; break
    if i < 3: time.sleep(4)
if not alive: findings.append(dict(id="consumer-dead:%d" % (now // 600), what="Dum-E consumer process not running for 12 s (cron job dume_consumer.py loop)"))

# 3) pending queue > 0 for 10 min
since = prev.get("pending_since")
try:
    sys.path.insert(0, HERE); import dume_queue as Q
    async def depth():
        nc, js = await Q.connect()
        try: return await Q.queue_depth(js)
        finally: await nc.close()
    d = asyncio.run(asyncio.wait_for(depth(), 20))
    if "error" in d: raise RuntimeError(d["error"])
    pend = d.get("pending", 0) + d.get("ack_pending", 0)
    if pend > 0:
        since = since or now
        if now - since >= WIN: findings.append(dict(id="pending:%d" % since, what="queue pending %s (pending %s, ack_pending %s) for %d min" % (pend, d.get("pending"), d.get("ack_pending"), (now - since) // 60)))
    else: since = None
except Exception as e:
    not_checked.append("queue: %s" % str(e)[:80]); since = prev.get("pending_since")

# 4) ledger sync older than 10 min (cron ledger.py sync every 5 min appends to state/ledger.out)
try:
    age = now - os.path.getmtime(os.path.join(ST, "ledger.out"))
    if age > WIN: findings.append(dict(id="ledger-stale:%d" % (os.path.getmtime(os.path.join(ST, "ledger.out")) // 600), what="ledger sync last wrote state/ledger.out %d min ago" % (age // 60)))
except Exception as e: not_checked.append("ledger: %s" % str(e)[:80])

alerted = {k: v for k, v in (prev.get("alerted") or {}).items() if now - v < 86400}
new = [f for f in findings if f["id"] not in alerted]
sent = None
if new:
    text = "DUM-E WATCH: %d new finding(s): " % len(new) + " | ".join(f["what"] for f in new[:5]) + (" | +%d more" % (len(new) - 5) if len(new) > 5 else "")
    if DRY: sent = "dry-run, not sent"
    else:
        p = subprocess.run([sys.executable if False else "python3", os.path.join(HERE, "pipeline", "wo.py"), "send", "--lead", "wanda", "--from", "dume-watch", "--no-gh", text], capture_output=True, text=True, timeout=60, cwd=os.path.join(HERE, "pipeline"))
        sent = (p.stdout.strip() or p.stderr.strip())[:80]
        if sent.startswith("sent"):
            for f in new: alerted[f["id"]] = now
res = dict(ok=not findings and not not_checked, time=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now + 4 * 3600)) + " Dubai", findings=[f["what"] for f in findings], new=len(new), sent=sent, not_checked=not_checked, pending_since=since, alerted=alerted)
if DRY: print(json.dumps({k: v for k, v in res.items() if k != "alerted"}, indent=1))
else:
    json.dump(res, open(OUT + ".tmp", "w")); os.replace(OUT + ".tmp", OUT)
    if findings or not_checked: print(json.dumps({k: v for k, v in res.items() if k != "alerted"}))
