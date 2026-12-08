"""Row 2262: a KVLedger that made its own asyncio loop gives its 3 descriptors back when it is dropped; a loop passed in is never closed; no nats drain. No live KV: the bucket and guard are never touched."""
import asyncio
import io
import contextlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import kv_ledger  # noqa: E402


def fds():
    return len(os.listdir("/proc/self/fd" if os.path.isdir("/proc/self/fd") else "/dev/fd"))      # Linux, else macOS


def make(**k):
    return kv_ledger.KVLedger(None, None, "t", **k)


class Defect2262(unittest.TestCase):
    def test_ownership_of_the_loop_is_recorded(self):
        own = make()
        loop = asyncio.new_event_loop()
        try:
            given = make(loop=loop)
            self.assertEqual((own._own_loop, given._own_loop), (True, False))
        finally:
            own.close()
            loop.close()

    def test_a_dropped_ledger_gives_its_descriptors_back(self):
        before = fds()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            led = make()
            self.assertEqual(fds(), before + 3)
            drained = []
            led.nc = type("NC", (), {"drain": lambda self_: drained.append(1)})()
            del led
            self.assertEqual(fds(), before)
            loop = asyncio.new_event_loop()
            given = make(loop=loop)
            del given
            self.assertFalse(loop.is_closed())
            loop.close()
            closed = make()
            closed.close()
            del closed
            running = make()
            asyncio.set_event_loop(None)
            ran = []
            running.loop.call_soon(lambda: (running.__del__(), ran.append(1), running.loop.stop()))
            running.loop.call_later(10, running.loop.stop)      # a 10 s guard: where __del__ is missing the loop would run for ever; it stops here and the assert below fails
            running.loop.run_forever()
            self.assertEqual(ran, [1])
            self.assertFalse(running.loop.is_closed())
            running.close()
        self.assertEqual((drained, err.getvalue()), ([], ""))
        self.assertEqual(fds(), before)

    def test_fifty_ledgers_leak_no_descriptors(self):
        before = fds()
        for _ in range(50):
            make()
        self.assertEqual(fds(), before)

    def test_a_ledger_that_borrows_the_loop_keeps_the_maker_alive(self):
        """check_reads and check_moves build a second ledger over loop=first.loop and let the first go: the loop must stay open while the second lives, and be given back after."""
        before = fds()
        first = make()
        second = make(loop=first.loop)
        loop = second.loop
        del first
        self.assertFalse(loop.is_closed())
        self.assertEqual(loop.run_until_complete(asyncio.wait_for(asyncio.sleep(0, "ok"), 10)), "ok")      # a 10 s guard: on a closed loop this raises at once, it never waits
        del second, loop
        self.assertEqual(fds(), before)


if __name__ == "__main__":
    unittest.main()
