#!/usr/bin/env python3
"""stop_report: Stop / SubagentStop hook. Tells Jarvis and Wanda when a session stops AND its git head or open-PR state changed.
Alan approved 28-11 ~20:00. stdlib only, Python 3.9 compatible. NEVER blocks: always exit 0, nothing on stdout (except --dry-run),
errors go to ~/.cache/stop_report/errors.log.

Env: STOP_REPORT_WHO (sender name), STOP_REPORT_SAY (command prefix, called as <prefix> <lead> "<msg>"),
     STOP_REPORT_HOME (state dir, default ~/.cache/stop_report), STOP_REPORT_NOW (epoch seconds, tests only).
Gate: send only when the fingerprint (head + branch + open PR heads) differs from the last SENT one, and at most one per 120 s per WHO.
A held change is not lost: the fingerprint is saved only when sent, so the next allowed run sends it."""
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time

WINDOW = 120
DEADLINE = 8.0
LEADS = ("jarvis", "wanda")
START = time.time()


def home():
    return os.environ.get("STOP_REPORT_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "stop_report")


def now():
    try:
        return float(os.environ["STOP_REPORT_NOW"])
    except (KeyError, ValueError):
        return time.time()


def log_error(msg):
    try:
        os.makedirs(home(), exist_ok=True)
        with open(os.path.join(home(), "errors.log"), "a") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), str(msg)[:500]))
    except Exception:
        pass


def run(cmd, cwd=None, timeout=5, env=None):
    left = DEADLINE - (time.time() - START)
    if left <= 0.3:
        raise RuntimeError("deadline")
    p = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=min(timeout, left), universal_newlines=True)
    return p.returncode, p.stdout


def who_from(cwd):
    w = os.environ.get("STOP_REPORT_WHO", "").strip()
    if not w:
        try:
            w = open("/etc/creaite-lead-team").read().split()[0]
        except Exception:
            w = ""
    if not w and cwd:
        w = os.path.basename(cwd.rstrip("/"))
    if not w:
        try:
            w = socket.gethostname().split(".")[0]
        except Exception:
            w = ""
    w = re.sub(r"[^A-Za-z0-9_.-]", "", w)
    return w or "unknown"


def git_info(cwd):
    """(head, branch) or (None, None) when cwd is not a git repo."""
    try:
        rc, out = run(["git", "rev-parse", "HEAD"], cwd=cwd)
        if rc != 0 or not out.strip():
            return None, None
        head = out.strip()
        rc, b = run(["git", "branch", "--show-current"], cwd=cwd)
        b = b.strip() if rc == 0 else ""
        return head, b or "detached"
    except Exception as e:
        log_error("git: %s" % e)
        return None, None


def pr_state(cwd, who, head):
    """Sorted ['N:oid'] list, [] for none, or None = not checked. Cached 60 s per who+cwd+head."""
    try:
        if not shutil.which("gh"):
            return None
        rc, url = run(["git", "remote", "get-url", "origin"], cwd=cwd)
        if rc != 0 or "github.com" not in url:
            return None
        cache = os.path.join(home(), "gh_%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", who))
        try:
            c = json.load(open(cache))
            if c.get("key") == [cwd, head] and now() - c.get("t", 0) < 60:
                return c["prs"]
        except Exception:
            pass
        rc, out = run(["gh", "pr", "list", "--state", "open", "--author", "@me", "--json", "number,headRefOid", "--limit", "50"],
                      cwd=cwd, timeout=5)
        if rc != 0:
            return None
        prs = sorted("%s:%s" % (p["number"], p["headRefOid"]) for p in json.loads(out))
        try:
            os.makedirs(home(), exist_ok=True)
            json.dump({"key": [cwd, head], "t": now(), "prs": prs}, open(cache, "w"))
        except Exception:
            pass
        return prs
    except Exception as e:
        log_error("gh: %s" % e)
        return None


def last_text(data):
    t = data.get("last_assistant_message")
    if isinstance(t, dict):
        t = t.get("text") or t.get("content")
    if not isinstance(t, str) or not t.strip():
        t = None
        p = data.get("transcript_path")
        try:
            if p and os.path.isfile(p):
                with open(p, "rb") as f:
                    f.seek(0, 2)
                    size = f.tell()
                    f.seek(max(0, size - 131072))
                    tail = f.read().decode("utf-8", "replace")
                for line in reversed(tail.splitlines()):
                    try:
                        o = json.loads(line)
                    except Exception:
                        continue
                    m = o.get("message") if isinstance(o.get("message"), dict) else o
                    if (o.get("type") or m.get("role")) != "assistant" and m.get("role") != "assistant":
                        continue
                    c = m.get("content")
                    if isinstance(c, list):
                        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
                    if isinstance(c, str) and c.strip():
                        t = c
                        break
        except Exception as e:
            log_error("transcript: %s" % e)
    if not t:
        return ""
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"[A-Fa-f0-9]{40,}", "[hex]", t)
    t = re.sub(r"(github_pat_|ghp_|gho_|ghs_|sk-ant-|xox[baprs]-)\S*", "[redacted]", t)
    return t[:120]


def build(who, data, head, branch, prs, event):
    hhmm = time.strftime("%H:%M", time.gmtime(now() + 4 * 3600))
    sub = event == "SubagentStop"
    parts = "%s STOP %s Dubai" % (who, hhmm)
    if sub and data.get("agent_type"):
        parts += " (agent %s)" % str(data["agent_type"])[:30]
    prtxt = "none" if prs == [] else ("PR state not checked" if prs is None else ", ".join("#%s" % p[:p.index(":") + 8] for p in prs[:4]))
    msg = "%s: head %s branch %s; PRs %s" % (parts, (head or "none")[:8], (branch or "none")[:40], prtxt)
    lt = last_text(data)
    if lt:
        msg += "; last: " + lt
    return msg[:300]


def load_state(who):
    try:
        return json.load(open(os.path.join(home(), re.sub(r"[^A-Za-z0-9_.-]", "_", who) + ".json")))
    except Exception:
        return {}


def save_state(who, fp, t):
    os.makedirs(home(), exist_ok=True)
    path = os.path.join(home(), re.sub(r"[^A-Za-z0-9_.-]", "_", who) + ".json")
    json.dump({"fp": fp, "t": t}, open(path + ".tmp", "w"))
    os.replace(path + ".tmp", path)


def sender_for(base):
    """Return a function lead,msg -> bool. Order: STOP_REPORT_SAY; comms say.sh; box_msg.py (lead boxes, Jarvis only); tower wo.py."""
    env = dict(os.environ, WO_FROM=base)
    pre = os.environ.get("STOP_REPORT_SAY", "").strip()
    cands = []
    if pre:
        cands.append(shlex.split(pre))
    else:
        h = os.path.expanduser("~")
        s = "/Users/alanmahon/dev.env/comms/_tools/say.sh"
        if os.path.isfile(s):
            cands.append(["bash", s])
        elif os.path.isfile(os.path.join(h, "bin", "box_msg.py")):
            cands.append(["python3", os.path.join(h, "bin", "box_msg.py"), "say"])  # no lead arg: goes to Jarvis only
        elif os.path.isfile(os.path.join(h, "wo", "pipeline", "wo.py")):
            cands.append(["python3", os.path.join(h, "wo", "pipeline", "wo.py"), "send", "--from", base, "--no-gh", "--lead"])
        elif os.path.isfile(os.path.join(h, "wo", "wo.py")):
            cands.append(["python3", os.path.join(h, "wo", "wo.py"), "say"])

    def send(lead, msg):
        if not cands:
            log_error("no send command found")
            return False
        c = cands[0]
        if c[:2] == ["python3", os.path.join(os.path.expanduser("~"), "bin", "box_msg.py")] and not pre:
            if lead != "jarvis":
                return False  # box_msg has one channel (Jarvis)
            cmd = c + [msg]
        elif c[-1] == "--lead":
            cmd = c + [lead, msg]
        else:
            cmd = c + [lead, msg]
        try:
            rc, _ = run(cmd, timeout=4, env=env)
            if rc != 0:
                log_error("send %s rc=%s" % (lead, rc))
            return rc == 0
        except Exception as e:
            log_error("send %s: %s" % (lead, e))
            return False
    return send


def main(argv):
    dry = "--dry-run" in argv
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    except Exception:
        raw = ""
    try:
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            data = {}
    except Exception:
        data = {}
    event = data.get("hook_event_name") or "Stop"
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and os.path.isdir(data.get("cwd", "")) else os.getcwd()
    base = who_from(cwd)
    who = base + (":sub" if event == "SubagentStop" else "")
    head, branch = git_info(cwd)
    prs = pr_state(cwd, base, head) if head else None
    fp = "%s|%s|%s" % (head, branch, "notchecked" if prs is None else ",".join(prs))
    st = load_state(who)
    t = now()
    changed = st.get("fp") != fp
    allowed = (t - st.get("t", 0)) >= WINDOW
    msg = build(who, data, head, branch, prs, event)
    if dry:
        print(msg)
        sys.stderr.write("gate: changed=%s window_ok=%s (dry run, nothing sent, no state saved)\n" % (changed, allowed))
        return
    if not (changed and allowed):
        return
    send = sender_for(base)
    ok = [send(l, msg) for l in LEADS]
    if any(ok):
        save_state(who, fp, t)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except BaseException as e:  # never fail the stop
        log_error("fatal: %r" % (e,))
    sys.exit(0)
