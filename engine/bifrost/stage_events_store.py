"""stage_events_store: the JetStream side of row 1879 (AP4 to AP9): the one object the tower hands to stage_events. stage_events is PURE over a store; this module is the store.
  JsAppender(js)       async append(subject, payload, msg_id) -> True stored / False the stream already holds msg_id (Nats-Msg-Id). What ledger_guard.STAGE_EVENT_STORE is set to.
  LazyAppender()       the same, connecting on its first append (the creds file ~/wo/nats.cred, NATS_URL as the live feed does) and again when the running event loop is another one; for a script that opens no connection of its own.
  open_reader()        -> Reader with read_all() -> [(subject, payload bytes)], SYNC (the feed is a plain script): reads the whole stream ENGINE_EVENTS with an ordered consumer; ANY failure raises (stage_events.read_events turns it into NOT CHECKED).
  ensure_stream(js)    creates the stream ENGINE_EVENTS (file storage, limits retention, subjects ENGINE_EVENTS.>, 14 days of Nats-Msg-Id memory) when it is absent and changes nothing when it exists. `python3 stage_events_store.py ensure --dry` prints the config and connects to nothing.
Read side rules: the count of the stream is read first and exactly that many messages must arrive before the timeout; fewer is an error, never a shorter list. A stream that does not exist is an error (the feed says 'stage moves not checked').
LIMIT: written against nats-py's documented calls (publish with headers, stream_info, subscribe with ordered_consumer) and tested with a fake JetStream only: it has NEVER run against the real tower server (no nats-server here). First live use is a dry look by the tower lead: `ensure --dry`, then `ensure`, then one read_all().
LIMIT: nothing here publishes by itself; ledger_guard publishes only when STAGE_EVENT_STORE is set (the tower, after the stream exists)."""
import asyncio
import os
import sys

try:
    from . import regfile
except ImportError:      # the tower copies the modules flat next to each other
    import regfile

STREAM = "ENGINE_EVENTS"
SUBJECTS = ["ENGINE_EVENTS.>"]
DUP_WINDOW_S = 14 * 86400          # how long a Nats-Msg-Id is remembered: a retried publish within 14 days is a duplicate, never a second event
READ_TIMEOUT_S = 10.0
CRED = os.path.join("~", "wo", "nats.cred")
DEFAULT_URL = "nats://100.65.54.105:4222"       # the live feed's default (bifrost_feed.py); NATS_URL overrides it


def stream_config():
    """PURE. The stream as keyword arguments of nats.js.api.StreamConfig."""
    return {"name": STREAM, "subjects": list(SUBJECTS), "retention": "limits", "storage": "file", "max_age": 0, "duplicate_window": float(DUP_WINDOW_S), "description": "row 1879: the engine stage event log (one event per KV revision)"}


async def connect(nats_mod=None, cred=CRED, environ=None):
    """-> (nc, js) with the user and password of the cred file 'user:password' (never printed, never logged)."""
    nats_mod = nats_mod or __import__("nats")
    env = os.environ if environ is None else environ
    u, _, w = regfile.read_regular_text(os.path.expanduser(cred)).strip().partition(":")      # opened once: a FIFO is refused, never a hang
    nc = await nats_mod.connect(env.get("NATS_URL", DEFAULT_URL), connect_timeout=5, max_reconnect_attempts=2, user=u, password=w)
    return nc, nc.jetstream()


class JsAppender:
    def __init__(self, js):
        self.js = js

    async def append(self, subject, payload, msg_id):
        if not isinstance(subject, str) or not subject.startswith("ENGINE_EVENTS.") or not isinstance(payload, bytes) or not isinstance(msg_id, str) or not msg_id:
            raise ValueError("not checked: subject, payload or msg id is not usable")
        ack = await self.js.publish(subject, payload, stream=STREAM, headers={"Nats-Msg-Id": msg_id})
        return not bool(getattr(ack, "duplicate", False))


class LazyAppender:
    """Connects on the first append, and again when the event loop of the call is not the one of the connection (every asyncio.run is a new loop). Keeps no thread, no file."""
    def __init__(self, connect_fn=connect):
        self._connect, self._loop, self._nc, self._app = connect_fn, None, None, None

    async def append(self, subject, payload, msg_id):
        loop = asyncio.get_running_loop()
        if self._app is None or self._loop is not loop:
            self._nc, js = await self._connect()
            self._loop, self._app = loop, JsAppender(js)
        return await self._app.append(subject, payload, msg_id)

    async def close(self):
        nc, self._nc, self._app, self._loop = self._nc, None, None, None
        if nc is not None:
            await nc.close()


async def fetch_all(js, timeout=READ_TIMEOUT_S):
    """-> [(subject, payload bytes)] of the whole stream, oldest first. Raises when the stream is absent or fewer messages arrive than the stream counted."""
    info = await js.stream_info(STREAM)
    n = int(info.state.messages)
    if n == 0:
        return []
    sub = await js.subscribe(SUBJECTS[0], stream=STREAM, ordered_consumer=True)
    out = []
    try:
        while len(out) < n:
            m = await sub.next_msg(timeout=timeout)
            out.append((m.subject, m.data))
    finally:
        try:
            await sub.unsubscribe()
        except Exception:
            pass
    return out


class Reader:
    def __init__(self, connect_fn=connect, timeout=READ_TIMEOUT_S):
        self._connect, self._timeout = connect_fn, timeout

    def read_all(self):
        async def go():
            nc, js = await self._connect()
            try:
                return await fetch_all(js, self._timeout)
            finally:
                await nc.close()
        return asyncio.run(go())


def open_reader():
    return Reader()


async def ensure_stream(js, api=None):
    """-> 'exists' | 'created'. Never changes an existing stream. api = nats.js.api (injected in tests)."""
    try:
        await js.stream_info(STREAM)
        return "exists"
    except Exception as e:
        if type(e).__name__ not in ("NotFoundError", "StreamNotFound") and "not found" not in str(e).lower():
            raise
    api = api or __import__("nats.js.api", fromlist=["StreamConfig"])
    cfg = stream_config()
    await js.add_stream(api.StreamConfig(name=cfg["name"], subjects=cfg["subjects"], retention=api.RetentionPolicy.LIMITS, storage=api.StorageType.FILE, max_age=cfg["max_age"],
                                         duplicate_window=cfg["duplicate_window"], description=cfg["description"]))
    return "created"


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if a[:1] != ["ensure"]:
        print("usage: stage_events_store.py ensure [--dry]")
        return 2
    if "--dry" in a:
        print(stream_config())
        return 0

    async def go():
        nc, js = await connect()
        try:
            return await ensure_stream(js)
        finally:
            await nc.close()
    try:
        print("stream %s: %s" % (STREAM, asyncio.run(go())))
    except (OSError, ValueError) as e:      # the cred file is a FIFO, a symlink, a folder, too big or not utf-8: one line, never a traceback
        print("NOT CHECKED: stage stream not checked: %s" % type(e).__name__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
