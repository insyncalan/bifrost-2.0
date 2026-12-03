"""Builds a C10 fixture: a tiny git repo (tag v2.0.1 holds both merge commits) and a ledger with 2 merged tickets (stage 5) plus a RELEASE_PUBLISHED trigger. Usage: c10_fixture.py OUTDIR"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, ledger  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
repo = out / "repo"; repo.mkdir(exist_ok=True)
g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()
g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
shas = []
for i in (1, 2):
    (repo / ("f%d" % i)).write_text(str(i)); g("add", "."); g("commit", "-q", "-m", "c%d" % i); shas.append(g("rev-parse", "HEAD"))
g("tag", "v2.0.1")
path = out / "ledger.sqlite"
if path.exists():
    path.unlink()
con = db.migrate(db.connect(str(path))); n = [0]
def sub(t, typ, **x):
    n[0] += 1
    r = ledger.submit(con, {"ticket": t, "source": "t", "source_id": str(n[0]), "event": {"type": typ, **x}, "actor": "x", "role": "Builder", "ts": 1000 + n[0]}, writer="Builder")
    assert r["status"] == "accepted", r
for t, sha in zip(("101", "102"), shas):
    sub(t, "TICKET_CREATED"); sub(t, "READY_CHECK_PASSED", body_hash="h0"); sub(t, "MERGED", evidence=sha)
env = {"ticket": "None", "source": "github", "source_id": "release:v2.0.1:9", "event": {"type": "RELEASE_PUBLISHED", "evidence": "v2.0.1"}, "actor": "github-actions[bot]", "role": "GitHub", "ts": 5000}
ledger.inbox_put(con, "github:release:v2.0.1:9", env, 5000)
con.close()
print(path); print(repo)
