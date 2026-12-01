"""Row 1879 (follow-up, AP4 to AP9): bifrost/stage_events_store.py, the JetStream adapter, against a FAKE JetStream (no nats-server here, nothing real is opened). The real server is NOT CHECKED."""
import asyncio
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import stage_events as se, stage_events_store as st  # noqa: E402


class NotFoundError(Exception):
    pass


class Ack:
    def __init__(self, duplicate):
        self.duplicate = duplicate


class Msg:
    def __init__(self, subject, data):
        self.subject, self.data = subject, data


class State:
    def __init__(self, n):
        self.messages = n


class Info:
    def __init__(self, n):
        self.state = State(n)


class Sub:
    def __init__(self, msgs, drop=0):
        self.msgs, self.drop, self.gone = list(msgs), drop, False

    async def next_msg(self, timeout=None):
        if self.drop and len(self.msgs) <= self.drop:
            raise asyncio.TimeoutError()
        if not self.msgs:
            raise asyncio.TimeoutError()
        return self.msgs.pop(0)

    async def unsubscribe(self):
        self.gone = True


class FakeJS:
    def __init__(self, exists=True, count_lies=0):
        self.exists, self.msgs, self.ids, self.added, self.lies, self.calls, self.subs = exists, [], set(), [], count_lies, [], []

    async def publish(self, subject, payload, timeout=None, stream=None, headers=None):
        self.calls.append((subject, stream, dict(headers or {})))
        if not self.exists:
            raise NotFoundError("stream not found")
        mid = (headers or {}).get("Nats-Msg-Id")
        dup = mid in self.ids
        if not dup:
            self.ids.add(mid)
            self.msgs.append(Msg(subject, payload))
        return Ack(dup)

    async def stream_info(self, name):
        if not self.exists:
            raise NotFoundError("stream not found")
        return Info(len(self.msgs) + self.lies)

    async def subscribe(self, subject, stream=None, ordered_consumer=False, **kw):
        self.calls.append(("subscribe", subject, stream, ordered_consumer))
        s = Sub(self.msgs)
        self.subs.append(s)
        return s

    async def add_stream(self, cfg):
        self.added.append(cfg)
        self.exists = True


class FakeNC:
    def __init__(self, js):
        self.js, self.closed = js, False

    def jetstream(self):
        return self.js

    async def close(self):
        self.closed = True


def run(c):
    return asyncio.run(c)


def ev(t="1", rev=5, ts=1_800_000_000, frm=2, to=3):
    return {"ticket": t, "from": frm, "to": to, "ts": ts, "actor": "writer-x", "role": None, "basis": "ledger write rev %d" % rev, "pr": None, "source_rev": rev}


class TheAppender(unittest.TestCase):
    def test_a_publish_carries_the_msg_id_and_the_stream_and_a_repeat_is_a_duplicate(self):
        js = FakeJS()
        a = st.JsAppender(js)
        e = ev()
        self.assertEqual(run(se.arecord(a, e)), "written")
        self.assertEqual(run(se.arecord(a, e)), "duplicate")
        self.assertEqual(js.calls[0], ("ENGINE_EVENTS.stage.1", "ENGINE_EVENTS", {"Nats-Msg-Id": "1:5"}))
        self.assertEqual(len(js.msgs), 1)

    def test_a_missing_stream_or_a_bad_call_is_flagged_never_raised_by_the_writer(self):
        r = run(se.arecord(st.JsAppender(FakeJS(exists=False)), ev()))
        self.assertTrue(r.startswith("FLAGGED: NotFoundError"), r)
        for bad in (("OTHER.x", b"x", "k"), ("ENGINE_EVENTS.stage.1", "text", "k"), ("ENGINE_EVENTS.stage.1", b"x", "")):
            with self.assertRaises(ValueError):
                run(st.JsAppender(FakeJS()).append(*bad))

    def test_the_lazy_appender_connects_once_per_loop_and_again_in_a_new_loop(self):
        made = []

        async def conn():
            nc = FakeNC(FakeJS())
            made.append(nc)
            return nc, nc.js
        la = st.LazyAppender(conn)

        async def two():
            await la.append("ENGINE_EVENTS.stage.1", b"{}", "1:1")
            await la.append("ENGINE_EVENTS.stage.1", b"{}", "1:2")
        run(two())
        self.assertEqual(len(made), 1)
        run(two())                                                       # asyncio.run again = another loop: the old connection is not reused
        self.assertEqual(len(made), 2)

        async def close():
            await la.append("ENGINE_EVENTS.stage.1", b"{}", "1:3")
            await la.close()
        run(close())
        self.assertTrue(made[-1].closed)


class TheReader(unittest.TestCase):
    def reader(self, js):
        nc = FakeNC(js)

        async def conn():
            return nc, js
        return st.Reader(conn, timeout=0.01), nc

    def test_read_all_gives_every_stored_event_and_feeds_read_events(self):
        js = FakeJS()
        a = st.JsAppender(js)
        for e in (ev("2", 7, 1_800_000_050), ev("1", 5, 1_800_000_000)):
            run(se.arecord(a, e))
        rd, nc = self.reader(js)
        raw = rd.read_all()
        self.assertEqual([s for s, _ in raw], ["ENGINE_EVENTS.stage.2", "ENGINE_EVENTS.stage.1"])
        self.assertTrue(nc.closed)
        self.assertEqual(js.calls[-1], ("subscribe", "ENGINE_EVENTS.>", "ENGINE_EVENTS", True))
        self.assertTrue(js.subs[0].gone)
        evs, why = se.read_events(rd)
        self.assertEqual((why, [e["ticket"] for e in evs]), (None, ["1", "2"]))                  # oldest first by ts

    def test_an_empty_stream_is_an_empty_list_but_a_missing_one_is_an_error(self):
        rd, _ = self.reader(FakeJS())
        self.assertEqual(rd.read_all(), [])
        rd, nc = self.reader(FakeJS(exists=False))
        with self.assertRaises(NotFoundError):
            rd.read_all()
        evs, why = se.read_events(rd)
        self.assertEqual((evs, why), (None, "the event log could not be read: NotFoundError"))   # NOT CHECKED, never an empty list
        self.assertTrue(nc.closed)

    def test_fewer_messages_than_the_stream_counted_is_an_error_never_a_shorter_list(self):
        js = FakeJS(count_lies=1)
        run(st.JsAppender(js).append("ENGINE_EVENTS.stage.1", json.dumps(ev()).encode(), "1:5"))
        rd, nc = self.reader(js)
        evs, why = se.read_events(rd)
        self.assertEqual(evs, None)
        self.assertIn("could not be read", why)
        self.assertTrue(nc.closed)


class TheStream(unittest.TestCase):
    class Api:
        class RetentionPolicy:
            LIMITS = "limits"

        class StorageType:
            FILE = "file"

        class StreamConfig:
            def __init__(self, **kw):
                self.kw = kw

    def test_the_config_is_one_file_stream_with_a_long_dedup_window(self):
        c = st.stream_config()
        self.assertEqual((c["name"], c["subjects"], c["storage"], c["retention"], c["max_age"]), ("ENGINE_EVENTS", ["ENGINE_EVENTS.>"], "file", "limits", 0))
        self.assertEqual(c["duplicate_window"], 14 * 86400.0)
        self.assertTrue((se.SUBJECT % "1").startswith(c["subjects"][0][:-1]))          # every subject the writer uses is inside the stream's subjects

    def test_ensure_creates_an_absent_stream_once_and_never_changes_an_existing_one(self):
        js = FakeJS(exists=False)
        self.assertEqual(run(st.ensure_stream(js, self.Api)), "created")
        self.assertEqual(js.added[0].kw["name"], "ENGINE_EVENTS")
        self.assertEqual(run(st.ensure_stream(js, self.Api)), "exists")
        self.assertEqual(len(js.added), 1)

        class Boom(FakeJS):
            async def stream_info(self, name):
                raise ConnectionError("down")
        with self.assertRaises(ConnectionError):
            run(st.ensure_stream(Boom(), self.Api))                       # any other error is not read as 'absent'

    def test_the_cli_dry_run_connects_to_nothing_and_needs_the_word_ensure(self):
        import builtins
        import contextlib
        import io
        from unittest import mock
        calls = []

        def spy(name):
            async def boom(*a, **k):
                calls.append(name)
                raise AssertionError("%s was called" % name)
            return boom
        real_import = builtins.__import__

        def no_nats(name, *a, **k):
            if name == "nats" or name.startswith("nats."):
                calls.append("import " + name)
                raise AssertionError("nats was imported")
            return real_import(name, *a, **k)
        out = io.StringIO()
        with mock.patch.object(st, "connect", spy("connect")), mock.patch.object(st, "ensure_stream", spy("ensure_stream")), mock.patch.object(st.asyncio, "run", side_effect=lambda c: calls.append("asyncio.run")), \
                mock.patch.object(builtins, "__import__", no_nats), contextlib.redirect_stdout(out):
            self.assertEqual(st.main(["ensure", "--dry"]), 0)
            self.assertEqual(st.main([]), 2)
            self.assertEqual(st.main(["ensure", "--dry", "--x"]), 0)
        self.assertEqual(calls, [])
        self.assertIn("ENGINE_EVENTS.>", out.getvalue())

    def test_the_cli_without_dry_does_connect_and_ensure(self):
        """The spy of the dry test would be useless if main never reached them: without --dry both are called."""
        import contextlib
        import io
        from unittest import mock
        js = FakeJS(exists=False)
        nc = FakeNC(js)
        seen = []

        async def conn():
            seen.append("connect")
            return nc, js

        async def ens(j):
            seen.append("ensure_stream")
            return "created"
        with mock.patch.object(st, "connect", conn), mock.patch.object(st, "ensure_stream", ens), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(st.main(["ensure"]), 0)
        self.assertEqual(seen, ["connect", "ensure_stream"])
        self.assertTrue(nc.closed)
        self.assertIn("created", out.getvalue())


if __name__ == "__main__":
    unittest.main()
