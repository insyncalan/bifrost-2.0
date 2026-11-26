"""X.3: the Python adapter to the XState engine. The stored state goes to a Node process over JSON, the new state comes back. No second ledger:
this module keeps NO state; every request carries the stored snapshot (XState's own persisted snapshot, X.4) and the answer replaces it.
Same interface as engine.Engine (decide, derive, versions), so ledger.py, the scheduler and the tests do not change."""
import atexit
import json
import os
import subprocess
import threading
import weakref
from pathlib import Path

from .common import Rejected

XDIR = Path(__file__).resolve().parent.parent / "xstate"
WORKER_ENV = ("PATH", "LANG", "LC_ALL", "TZ")                            # what the node worker is given of this process's environment (PATH finds node)


def view(state):
    """The ticket context inside a stored state (an XState persisted snapshot has it under `context`; the older engine's state IS the context)."""
    return state["context"] if state and "context" in state and "status" in state else state


_ENGINES = weakref.WeakSet()


def _forked():
    """In a process that was just forked: the workers are the other process's."""
    for e in list(_ENGINES):
        e._leave()


os.register_at_fork(after_in_child=_forked)


class XEngine:
    def __init__(self, rulesets_dir=None):
        self._dir = str(rulesets_dir) if rulesets_dir else None
        self._lock = threading.Lock()
        self._n = 0
        self._broken = False
        self._rules = None                                                 # the gate files this engine runs on, as read: at the start, and at a reload
        self._start()
        _ENGINES.add(self)
        atexit.register(self.close)
        try:
            info = self._call({"op": "info"})
        except RuntimeError as e:
            self.close()
            raise RuntimeError("the xstate machine did not build: " + str(e)[:400]) from e
        self._rules = info["rulesets"]
        self.versions = info["versions"]
        self.kinds = info["kinds"]
        self.generic = info["generic"]
        self.config = info["config"]
        self.signers = info["signers"]
        self.handlers = info["handlers"]
        self.blank = info["blank"]

    def _start(self):
        env = {k: v for k, v in os.environ.items() if k in WORKER_ENV}       # 9.4: a minimal env, no secret of this process reaches node
        if self._dir:
            env["BIFROST_RULESETS"] = self._dir
        if self._rules is not None:
            env["BIFROST_RESUME"] = "1"
        self._p = subprocess.Popen(["node", "worker.mjs"], cwd=XDIR, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1, env=env)

    def _call(self, req):
        """One request, its own answer. An answer is used only when it carries the id of this request. A call that did not finish (an interrupt, a dead worker, a line that is not its answer) leaves
        the pipe in an unknown state, so the worker is thrown away and the next call starts a fresh one on the same gate files (the ones this engine read, whatever the folder holds now): the worker keeps no state."""
        with self._lock:
            if self._broken:
                self._stop()
                self._start()
                if self._rules is not None:
                    try:
                        self._ask({"op": "resume", "rulesets": self._rules})
                    except RuntimeError:
                        self._broken = True
                        raise
            return self._ask(req)

    def _ask(self, req):
        self._n += 1
        n = self._n
        self._broken = True                                                # until the answer is in hand
        try:
            self._p.stdin.write(json.dumps(dict(req, id=n)) + "\n")
            self._p.stdin.flush()
            line = self._p.stdout.readline()
        except OSError as e:
            raise RuntimeError(f"the xstate worker died: {e}") from e
        if not line:
            self._p.kill()
            raise RuntimeError("the xstate worker died: " + self._p.stderr.read()[:2000])
        try:
            ans = json.loads(line)
        except ValueError as e:
            raise RuntimeError("the xstate worker gave a line that is not an answer") from e
        if not isinstance(ans, dict) or ans.get("id") != n or isinstance(ans.get("id"), bool):
            raise RuntimeError(f"the xstate worker answered request {ans.get('id') if isinstance(ans, dict) else '?'}, not {n}: not used")
        self._broken = False
        if ans.get("error"):
            raise RuntimeError("xstate worker: " + ans["error"])
        return ans

    def _leave(self):
        """D5 (25-11): a worker is never shared over a fork. The forked process lets go of its copies of the pipes (what is in their buffers is not sent, the other process's worker ends with that process) and of
        the lock (a thread that is not here may hold it); its next call starts a worker of its own."""
        self._lock, self._broken = threading.Lock(), True
        for f in (self._p.stdin, self._p.stdout, self._p.stderr) if self._p else ():
            try:
                f.buffer.raw.close()
            except Exception:  # noqa: BLE001
                pass
        self._p = None

    def _stop(self):
        if self._p is None:
            return
        try:
            self._p.kill()
            self._p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        for f in (self._p.stdin, self._p.stdout, self._p.stderr):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass

    def decide(self, state, signed_by, event, ts, fold=False):
        """-> the new stored state (a persisted snapshot). Raises Rejected(reason); the input is never changed."""
        ans = self._call({"op": "decide", "snapshot": state, "signed_by": signed_by, "event": event, "ts": ts, "fold": fold})
        if ans.get("refusal"):
            raise Rejected(ans["refusal"])
        return ans["snapshot"]

    def derive(self, state):
        a = self._call({"op": "derive", "context": view(state)})
        return a["stage"], a["blocked_by"]

    def reload(self, rulesets_dir=None):
        ans = self._call({"op": "reload", "dir": str(rulesets_dir) if rulesets_dir else None})
        self.versions, self._rules = ans["versions"], ans["rulesets"]
        self._dir = str(rulesets_dir) if rulesets_dir else None             # (a fresh worker runs on self._rules)

    def close(self):
        if self._p is None:                                                # a forked process that never used it
            return
        try:
            if self._p.poll() is None:
                self._p.stdin.close()
                self._p.wait(timeout=5)
        except Exception:
            self._p.kill()
