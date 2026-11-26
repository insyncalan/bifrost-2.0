# xstate/ (Bifrost 2.0 state engine, XState v5)

Ruling (Human via the AI lead, 24-11): XState v5 is the engine, pinned 5.33.4, configured ONLY from the nine ruleset files in ../rulesets/. The Python/SQLite store stays; Python talks to Node over JSON (X.3). Offline scratch build.

- X.1 (done, FDE): `package.json` pins `"xstate": "5.33.4"` (exact), `package-lock.json` carries the registry integrity hash `sha512-eGNMu3BNqU0Z85P+ouYG5OCZqIABU+QsW6vUieFt9p9gOGs3C+BL10Exg7XdRPSXPQKlP6XoYpYf93r9VmW8mQ==` (equal to `npm view xstate@5.33.4 dist.integrity`). Install: `npm ci --ignore-scripts --no-audit --no-fund` (no install scripts run; xstate has no dependencies).
- X.2 `generate.mjs`: rulesets -> one machine (next).
- X.3 Python adapter (next).
