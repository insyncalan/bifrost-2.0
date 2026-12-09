"""Row 2296: `put_result` in the Dum-E queue refuses a reply that encodes to over 900000 bytes (the NATS max_payload is 1048576): it publishes one short reply with the same key, status `failed` and the reason `reply too large (N bytes, limit 900000)`; a smaller reply is published byte for byte as before.
Base file: the pinned live tower file tower-patch/fixtures/dume_queue.live-9bdda2df.py (sha256 checked) with tower-patch/dume_queue_put_result_size.patch applied to a temp copy with `patch -p1`. A fake JetStream, no NATS. It needs the `patch` program (a missing one is an error, never a skip)."""
import asyncio, hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
SRC, SHA = os.path.join(FX, "dume_queue.live-9bdda2df.py"), "9bdda2dfc2372d84"
PATCH = os.path.join(TP, "dume_queue_put_result_size.patch")
LIMIT = 900000


class JS:
    def __init__(self): self.sent = []
    async def publish(self, subject, data, **k): self.sent.append((subject, data))


def reply(n, key="k-2296-1"):
    """a result whose json.dumps encodes to exactly n bytes"""
    res = dict(key=key, status="done", op="x", detail={"t": ""})
    pad = n - len(json.dumps(res).encode()); assert pad >= 0
    res["detail"]["t"] = "a" * pad; assert len(json.dumps(res).encode()) == n
    return res


class PutResultSize(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = sys.modules.pop("dume_queue", None); c.path = list(sys.path)
        raw = open(SRC, "rb").read(); assert hashlib.sha256(raw).hexdigest().startswith(SHA), "%s is not the pinned file" % SRC
        shutil.copy(SRC, os.path.join(c.tmp, "dume_queue.py"))
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=c.tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        sys.path.insert(0, c.tmp); c.Q = importlib.import_module("dume_queue")
    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path; sys.modules.pop("dume_queue", None)
        if c.saved is not None: sys.modules["dume_queue"] = c.saved
        shutil.rmtree(c.tmp, ignore_errors=True)
    def put(self, res):
        js = JS(); asyncio.run(self.Q.put_result(js, res)); return js.sent

    def test_a_reply_over_one_mb_is_refused_with_a_stated_reason(self):
        sent = self.put(reply(1048577)); self.assertEqual(len(sent), 1)
        self.assertLess(len(sent[0][1]), 2000); out = json.loads(sent[0][1])
        self.assertEqual(out["status"], "failed"); self.assertIn("reply too large", json.dumps(out))
        self.assertIn("1048577 bytes, limit 900000", json.dumps(out))

    def test_a_reply_over_the_stated_limit_is_refused(self):
        sent = self.put(reply(LIMIT + 1)); self.assertEqual(len(sent), 1)
        self.assertEqual(json.loads(sent[0][1])["status"], "failed")
        self.assertEqual(len(self.put(reply(LIMIT))[0][1]), LIMIT)   # exactly the limit is still published

    def test_a_small_reply_is_unchanged(self):
        res = reply(1000); sent = self.put(res); self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1], json.dumps(res).encode()); self.assertEqual(sent[0][0], self.Q.result_subject(res["key"]))

    def test_the_refusal_keeps_the_request_key(self):
        res = reply(1048577, key="req-key-2296"); sent = self.put(res)
        self.assertEqual(len(sent), 1); self.assertEqual(json.loads(sent[0][1])["key"], "req-key-2296")
        self.assertEqual(sent[0][0], self.Q.result_subject("req-key-2296"))


if __name__ == "__main__": unittest.main()
