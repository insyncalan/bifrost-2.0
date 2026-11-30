"""In-memory fake of the nats KV bucket API that ledger.py / ledger_guard.py use: get, keys, history, put, update, create, delete, purge. No NATS needed."""
class KeyNotFound(Exception): pass
class _E:
    def __init__(s, key, value, revision): s.key, s.value, s.revision, s.created = key, value, revision, None
class FakeKV:
    def __init__(self): self._h = {}; self._rev = 0
    def _w(self, key, value):
        self._rev += 1; self._h.setdefault(key, []).append(_E(key, value, self._rev)); self._h[key] = self._h[key][-10:]; return self._rev
    async def get(self, key):
        if key not in self._h: raise KeyNotFound(key)
        return self._h[key][-1]
    async def keys(self):
        if not self._h: raise KeyNotFound("no keys")
        return list(self._h)
    async def history(self, key): return list(self._h.get(key, []))
    async def put(self, key, value): return self._w(key, value)
    async def create(self, key, value):
        if key in self._h: raise Exception("key exists")
        return self._w(key, value)
    async def update(self, key, value, last=None):
        if key not in self._h or self._h[key][-1].revision != last: raise Exception("wrong last sequence")
        return self._w(key, value)
    async def delete(self, key): self._h.pop(key, None)
    purge = delete
