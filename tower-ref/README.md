# tower-ref: read-only reference of the tower KV ledger

Copies of ~/wo/ledger_guard.py, ~/wo/ledger.py, ~/wo/web/bifrost_feed.py (tower, 30-11-2026). Reference only; do not edit here.

- Ledger = NATS KV bucket `ITEMS` (Alan 30-11 23:25: the only ledger). Key = plan issue number as a string ("1233"); non-item keys start with `_` (e.g. `_keeper_prs`). Value = JSON row: row, stage (0..8), release, title, owner, pr, hold, src, by, ts, plus optional fields listed in the ledger.py docstring (lines 1-13). History 10 per key.
- Reads: `await b.get(key)` (`.value` JSON bytes, `.revision`), `await b.keys()`, `await b.history(key)`. See `allrows()` in ledger.py.
- Writes: only `await ledger_guard.write(b, key, new, by=NAME, cmd=..., mode=update|put|create, last=rev, old=...)`. GuardedKV refuses direct put/update/create/delete/purge (DirectWriteRefused). `by` is required. Stage >= 1 writes also run tower stage gates (stage-0 lint, stage-7 evidence) that read tower files; they do not run off the tower. Log goes to ~/wo/state/ledger-fixes.log (tower).
- Connect: env `NATS_URL`, default `nats://100.65.54.105:4222`; user/password from tower `~/wo/nats.cred` (`user:password`), NOT included; ask Jarvis. `nats.connect(URL, user=, password=)`, `js.key_value("ITEMS")`.
- Bucket is created by `python3 ledger.py init`.
- bifrost_feed.py reads ledger.sqlite (read-only) at lines 321, 349 and 392.
- `fake_kv.py`: in-memory FakeKV (get/keys/history/put/update/create/delete) for dry runs: `ledger_guard.GuardedKV(FakeKV())`; pass `log_path=` to `write` to avoid tower paths.
