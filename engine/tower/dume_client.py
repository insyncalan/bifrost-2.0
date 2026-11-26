#!/usr/bin/env python3
"""dume_client.py: stdlib-only client for the scheduled writers (cron runs them under system python3, which has no nats-py). Shells to venv python dume_cli.py.
send(op, repo, target, payload, requester, key, wait=90) -> result dict, or dict(status='queued'|'error', ...). Never raises. Callers must treat only done/noop as success."""
import json, os, subprocess, sys, tempfile, time
H = os.path.expanduser("~"); sys.path.insert(0, H + "/wo")
def switch_on(name):
    try: return bool(json.load(open(H + "/wo/state/dume-switch.json")).get(name))
    except Exception: return False
def send(op, repo, target, payload, requester, key, reason="", wait=90, retry_sleep=3):
    res = _send_once(op, repo, target, payload, requester, key, reason, wait)
    if (res or {}).get("status") == "error":   # D6 retry: same key = same request ID, the queue de-duplicates, so one more try is safe
        time.sleep(retry_sleep); res = _send_once(op, repo, target, payload, requester, key, reason, wait)
    return res
def _send_once(op, repo, target, payload, requester, key, reason, wait):
    req = dict(v=1, key=key, op=op, repo={"plan": "insyncalan/clark-plan", "code": "insyncalan/clark"}.get(repo, repo), target=str(target or ""), payload=payload or {}, requester=requester, reason=reason, ts=__import__("time").time().__int__())
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False); json.dump(req, f); f.close()
    try:
        r = subprocess.run([H + "/wo/venv/bin/python", H + "/wo/dume_cli.py", "send", "--file", f.name, "--wait", str(wait), "--by", requester, "--key", key, "--json"], capture_output=True, text=True, timeout=wait + 60)
        try: return json.loads(r.stdout.strip().splitlines()[-1])
        except Exception: return dict(status="queued" if r.returncode == 3 else "error", key=key, detail=dict(error=(r.stdout + r.stderr)[-200:]))
    except Exception as e: return dict(status="error", key=key, detail=dict(error=str(e)[:150]))
    finally: os.unlink(f.name)
def ok(res): return (res or {}).get("status") in ("done", "noop")
