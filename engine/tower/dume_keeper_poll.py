"""dume_keeper_poll.py: Keeper's once-a-minute polling INSIDE the Dum-E consumer process (D5, Wanda 22-11, Alan: "GET this fixed").
Goal: dume_consumer.py + gh_shared.py are the only process that calls GitHub. The cycle is keeper.run_once() itself, run in a thread of the consumer process:
the same code, so the same ETag/304 semantics (state/keeper-state.json etags, If-None-Match), the same rate-limit bucket headers and logs (keeper_router, state/keeper-buckets.log),
the same GraphQL-first / REST-failover project #3 read, the same check-runs / status / PR reviews / issue-list reads, and every ledger write still goes through ledger_guard.write.
The transport is gh_shared.gh_raw (via keeper_router.gh_transport) in both places: nothing is re-implemented, so nothing can drift.
SWITCH: state/dume-keeper-inside.json {"enabled": true|false}. Missing / unreadable / anything but true = OFF (default). OFF: this module does nothing, keeper.py `once` (cron) polls as before.
ON: dume_consumer `once|loop` starts one cycle per process start (cron: every minute), keeper.py `once` becomes a pure reader that prints the last result (state/keeper-inside-result.json, the read-only store key).
Exclusion (23-11): the always-on loop holds its OWN lock state/keeper-inside.lock for the cycle (a second inside cycle = skipped, logged). state/keeper.lock (the lock the old cron keeper line used) is taken only around each Keeper write
(ledger_write, kv_set, the state save), a few ms to seconds, never for the whole cycle, so a cron Keeper that is still installed is never starved.
Read side only: the module itself makes no GitHub call and no ledger write. Never prints secrets."""
import asyncio, contextlib, fcntl, io, json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
H = os.path.expanduser("~")
def switch_file(): return os.environ.get("DUME_KEEPER_SWITCH") or H + "/wo/state/dume-keeper-inside.json"
def result_file(): return os.environ.get("DUME_KEEPER_RESULT") or H + "/wo/state/keeper-inside-result.json"
def own_lock_file(): return os.environ.get("DUME_KEEPER_OWN_LOCK") or H + "/wo/state/keeper-inside.lock"
def lock_file(): return os.environ.get("DUME_KEEPER_LOCK") or H + "/wo/state/keeper.lock"
def log_file(): return os.environ.get("DUME_KEEPER_LOG") or H + "/wo/state/dume.log"
def stamp(t=None): return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime((t or time.time()) + 14400))   # Dubai
def log(m):
    try:
        with open(log_file(), "a") as f: f.write(stamp() + " keeper-inside: " + m + "\n")
    except Exception: pass
def enabled():
    """True only when the switch file says {"enabled": true}. Missing file, bad JSON, any other value = False."""
    try: return json.load(open(switch_file())).get("enabled") is True
    except Exception: return False
def last_result():
    """the read-only store key: what the last inside cycle did (dict) or None. keeper.py `once` prints this when the switch is ON."""
    try:
        d = json.load(open(result_file())); d["age_s"] = int(time.time() - int(d.get("ts") or 0)); return d
    except Exception: return None
def _save(d):
    p = result_file(); tmp = p + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f)
    os.replace(tmp, p)
class WriteLock:
    """keeper.lock held only for the duration of one Keeper write. Waits up to `wait` s for a cron Keeper that holds it, then raises (the cycle is recorded as failed, redone next minute)."""
    def __init__(s, wait=40): s.wait, s.f = wait, None
    def __enter__(s):
        s.f = open(lock_file(), "a"); end = time.time() + s.wait
        while True:
            try: fcntl.flock(s.f, fcntl.LOCK_EX | fcntl.LOCK_NB); return s
            except OSError:
                if time.time() >= end: s.f.close(); s.f = None; raise RuntimeError("not checked: keeper.lock busy for %ss at a write" % s.wait)
                time.sleep(0.05)
    def __exit__(s, *a):
        if s.f is not None:
            try: fcntl.flock(s.f, fcntl.LOCK_UN); s.f.close()
            except Exception: pass
def guard_writes(keeper):
    """wrap keeper.ledger_write, keeper.kv_set (async) and keeper.save (sync) so each takes keeper.lock for that one write only. Idempotent; objects without these names (test fakes) are left alone."""
    if getattr(keeper, "_dk_guarded", False): return
    def mk(f):
        async def w(*a, **k):
            with WriteLock(): return await f(*a, **k)
        return w
    for name in ("ledger_write", "kv_set"):
        f = getattr(keeper, name, None)
        if f is not None and asyncio.iscoroutinefunction(f): setattr(keeper, name, mk(f))
    sv = getattr(keeper, "save", None)
    if sv is not None and not asyncio.iscoroutinefunction(sv):
        def w2(*a, **k):
            with WriteLock(): return sv(*a, **k)
        keeper.save = w2
    keeper._dk_guarded = True
async def run_cycle(keeper=None):
    """one Keeper cycle in this process. Returns the result dict (also saved to the result file). Never raises."""
    t0 = time.time(); res = dict(ts=int(t0), at=stamp(t0), ok=False, skipped="", err="", out=None, ms=0, calls=0)
    lk = None
    try:
        lk = open(own_lock_file(), "a")
        try: fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError: res["skipped"] = "keeper-inside.lock busy (another inside cycle is running)"; log(res["skipped"]); _save(res); return res
        if keeper is None: import keeper
        guard_writes(keeper)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): await keeper.run_once()   # prints one JSON line (events304 / events200 / writes / calls_err ...)
        try: res["out"] = json.loads(buf.getvalue().strip().splitlines()[-1])
        except Exception: res["out"] = None
        res["ok"] = bool(res["out"]) and not res["out"].get("calls_err")
    except BaseException as e:   # run_once re-raises after its own audit line; here it is only recorded
        res["err"] = ("%s: %s" % (type(e).__name__, str(e)))[:200]; log("cycle failed (not checked): " + res["err"])
        if isinstance(e, (KeyboardInterrupt, SystemExit)): raise
    finally:
        try:
            import keeper_router; res["calls"] = keeper_router.get().calls
        except Exception: pass
        res["ms"] = int((time.time() - t0) * 1000)
        if lk is not None:
            try: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
            except Exception: pass
        try: _save(res)
        except Exception as e: log("result not saved: %s" % str(e)[:80])
    return res
def _thread_main(keeper=None):
    try: asyncio.run(run_cycle(keeper))
    except BaseException as e: log("thread ended: %s: %s" % (type(e).__name__, str(e)[:100]))
def start(keeper=None):
    """called once per consumer process start. Switch OFF -> returns None and does nothing. ON -> starts the cycle in a daemon thread (the queue loop keeps running) and returns the thread."""
    if not enabled(): return None
    t = threading.Thread(target=_thread_main, args=(keeper,), name="keeper-inside", daemon=True); t.start(); return t
def finish(t, wait=30):
    """after the queue loop ends: give the cycle up to `wait` s to finish, then leave it (a daemon thread; an unfinished cycle is redone next minute, state is saved only at the end, ledger writes are CAS)."""
    if t is None: return
    t.join(wait)
    if t.is_alive(): log("cycle still running after %ss at process end: left to be redone next minute" % wait)
